"""Adaptateurs SQLite des moteurs métier : une transaction atomique par opération."""
import json

from app.storage import StorageError, decimal_minor, dumps, minor, utc_now
from app.services.business_validator import CURRENCY_SCALE
from app.services.retailer_engine import RetailerEngine, Payment
from app.services.iso_flow_engine import IsoFlowEngine, Flow, Transfer, Entry


class PersistentRetailerEngine:
    def __init__(self, database, max_requests=2000):
        self.database, self.max_requests = database, max_requests

    def handle(self, payload, scenario="approved", request_id=None):
        if self.database is None:
            raise StorageError()
        with self.database.transaction(write=True) as conn:
            engine = RetailerEngine(self.max_requests)
            for r in conn.execute("SELECT * FROM nexo_requests"):
                engine._requests[(r["poi_id"], r["sale_id"], r["service_id"])] = (
                    r["fingerprint"], json.loads(r["response_json"]))
            before = {}
            for r in conn.execute("SELECT * FROM nexo_payments"):
                scale = CURRENCY_SCALE[r["currency"]]
                p = Payment(r["sale_id"], r["poi_id"], r["service_id"], r["transaction_id"],
                            r["poi_transaction_id"], decimal_minor(r["amount_minor"], scale),
                            r["currency"], r["state"], r["error"],
                            decimal_minor(r["refunded_minor"], scale), r["reason"])
                engine._by_service[(p.poi_id,p.sale_id,p.service_id)] = p
                engine._by_sale_txn[(p.poi_id,p.sale_id,p.transaction_id)] = p
                engine._by_poi_txn[p.poi_transaction_id] = p
                before[p.poi_transaction_id] = self._state(p)

            outcome = engine.handle(payload, scenario)
            h = payload.SaleToPOIRequest.MessageHeader
            key = (h.POIID, h.SaleID, h.ServiceID)
            stamp = utc_now()
            if not outcome.replayed:
                digest, response = engine._requests[key]
                conn.execute("""INSERT INTO nexo_requests VALUES(?,?,?,?,?,?,?,?,?)""",
                             (*key,h.MessageCategory,scenario,digest,
                              dumps(payload.model_dump(mode="json",exclude_none=True)),dumps(response),stamp))
                for pid,p in engine._by_poi_txn.items():
                    if pid not in before:
                        scale = CURRENCY_SCALE[p.currency]
                        conn.execute("""INSERT INTO nexo_payments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (pid,p.poi_id,p.sale_id,p.service_id,p.transaction_id,p.currency,minor(p.amount,scale),
                             minor(p.refunded,scale),p.state,p.error,p.reason,stamp,stamp))
                    elif before[pid] != self._state(p):
                        conn.execute("""UPDATE nexo_payments SET refunded_minor=?,state=?,error=?,reason=?,updated_at=?
                                        WHERE poi_transaction_id=?""",
                                     (minor(p.refunded,CURRENCY_SCALE[p.currency]),p.state,p.error,p.reason,stamp,pid))
            decision = outcome.body["SaleToPOIResponse"][h.MessageCategory+"Response"]["Response"]["Result"]
            event = ("SIMULATED_TIMEOUT" if outcome.timeout else "REPLAY" if outcome.replayed else
                     "DEMO_SUCCESS" if decision=="Success" else "DEMO_FAILURE")
            self.database.add_audit(conn,"NEXO_RETAILER_DEMO",request_id,event,504 if outcome.timeout else 200)
            return outcome

    @staticmethod
    def _state(p):
        return p.state,p.refunded,p.error,p.reason


class PersistentIsoFlowEngine:
    def __init__(self,database,max_flows=100,max_transfers=1000,max_statements=2000):
        self.database=database
        self.max_flows,self.max_transfers,self.max_statements=max_flows,max_transfers,max_statements

    def _load(self,conn):
        engine=IsoFlowEngine(self.max_flows,self.max_transfers)
        date=conn.execute("SELECT value FROM db_metadata WHERE key='opening_date'").fetchone()
        if date is None:
            raise StorageError(503,"DATABASE_INVARIANT_FAILED")
        engine._session_date=date[0]
        engine._balances={r["iban"]:decimal_minor(r["balance_minor"]) for r in conn.execute("SELECT * FROM iso_accounts")}
        for r in conn.execute("SELECT * FROM iso_flows"):
            flow=Flow(r["flow_id"],r["msgid"],r["fingerprint"],[],r["stage"],r["pacs_id"])
            engine._flows[flow.flow_id]=flow
            engine._by_msg[flow.msgid]=flow.flow_id
        for r in conn.execute("SELECT * FROM iso_transfers ORDER BY flow_id,ordinal"):
            t=Transfer(r["block_id"],r["instr_id"],r["e2e"],r["debtor"],r["creditor"],
                       r["debtor_name"],r["creditor_name"],decimal_minor(r["amount_minor"]),r["txid"],
                       r["uetr"],r["status"],r["reason"])
            engine._flows[r["flow_id"]].transfers.append(t)
            engine._e2e.add(t.e2e)
        for r in conn.execute("SELECT * FROM iso_messages ORDER BY flow_id,ordinal"):
            engine._flows[r["flow_id"]].messages.append({
                "type":r["message_type"],"referenceVersion":r["reference_version"],"profile":r["profile"],
                "messageId":r["message_id"],"sender":r["sender"],"receiver":r["receiver"],
                "document":json.loads(r["document_json"]),"xml":r["xml"]})
        for r in conn.execute("SELECT * FROM iso_actions"):
            engine._flows[r["flow_id"]].actions[r["action_id"]]=r["action"]
        for r in conn.execute("""SELECT e.*,t.e2e,t.uetr FROM iso_ledger_entries e
                                 JOIN iso_transfers t ON t.txid=e.txid ORDER BY e.rowid"""):
            engine._entries.append(Entry(r["account"],decimal_minor(r["amount_minor"]),r["direction"],
                                         r["booking_date"],r["entry_id"],r["e2e"],r["txid"],r["uetr"]))
        return engine

    def _save(self,conn,engine,flow,new,previous_messages,previous_actions,previous_entries):
        stamp=utc_now()
        if new:
            conn.execute("INSERT INTO iso_flows VALUES(?,?,?,?,?,?,?)",
                         (flow.flow_id,flow.msgid,flow.fingerprint,flow.stage,flow.pacs_id,stamp,stamp))
        else:
            conn.execute("UPDATE iso_flows SET stage=?,pacs_id=?,updated_at=? WHERE flow_id=?",
                         (flow.stage,flow.pacs_id,stamp,flow.flow_id))
        for i,t in enumerate(flow.transfers):
            if new:
                conn.execute("INSERT INTO iso_transfers VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (t.txid,t.uetr,flow.flow_id,i,t.block,t.instr,t.e2e,t.debtor,t.creditor,
                              t.debtor_name,t.creditor_name,minor(t.amount),"EUR",t.status,t.reason))
            else:
                conn.execute("UPDATE iso_transfers SET status=?,reason=? WHERE txid=?",
                             (t.status,t.reason,t.txid))
        for i,m in enumerate(flow.messages[previous_messages:],previous_messages):
            conn.execute("INSERT INTO iso_messages VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (flow.flow_id,i,m["messageId"],m["type"],m["referenceVersion"],m["profile"],
                          m["sender"],m["receiver"],dumps(m["document"]),m["xml"],stamp))
        for aid,action in flow.actions.items():
            if aid not in previous_actions:
                conn.execute("INSERT INTO iso_actions VALUES(?,?,?,?)",(flow.flow_id,aid,action,stamp))
        for e in engine._entries[previous_entries:]:
            conn.execute("INSERT INTO iso_ledger_entries VALUES(?,?,?,?,?,?,?,?)",
                         (e.entry_id,e.txid,e.account,minor(e.amount),"EUR",e.direction,e.date,stamp))
        # Chaque transfert réglé a exactement deux écritures et les soldes sont identiques au moteur.
        for t in flow.transfers:
            count=conn.execute("SELECT count(*) FROM iso_ledger_entries WHERE txid=?",(t.txid,)).fetchone()[0]
            if count!=(2 if t.status=="ACSC" else 0):
                raise StorageError(500,"DATABASE_INVARIANT_FAILED")
        actual={r["iban"]:r["balance_minor"] for r in conn.execute("SELECT * FROM iso_accounts")}
        if actual!={iban:minor(balance) for iban,balance in engine._balances.items()}:
            raise StorageError(500,"DATABASE_INVARIANT_FAILED")

    def _transaction(self,operation,request_id,write=True):
        if self.database is None:
            raise StorageError()
        with self.database.transaction(write=write) as conn:
            engine=self._load(conn)
            data=operation(conn,engine)
            self.database.add_audit(conn,"ISO20022_FLOW_DEMO",request_id,
                                    "REPLAY" if data.get("replayed") else "DEMO_PROCESSED",200)
            return data

    def submit(self,payload,scenario,validator,request_id=None):
        def operation(conn,engine):
            result=engine.submit(payload,scenario,validator)
            if not result["replayed"]:
                self._save(conn,engine,engine._flows[result["flowId"]],True,0,set(),len(engine._entries))
            return result
        return self._transaction(operation,request_id)

    def advance(self,flow_id,command,validator,request_id=None):
        def operation(conn,engine):
            original=engine._find(flow_id)
            before=(len(original.messages),set(original.actions),len(engine._entries))
            result=engine.advance(flow_id,command,validator)
            if not result["replayed"]:
                self._save(conn,engine,engine._flows[flow_id],False,*before)
            return result
        return self._transaction(operation,request_id)

    def get(self,flow_id,request_id=None):
        return self._transaction(lambda conn,engine:engine.get(flow_id),request_id,write=request_id is not None)

    def statement(self,account_id,validator,request_id=None):
        def operation(conn,engine):
            if conn.execute("SELECT count(*) FROM iso_statements").fetchone()[0]>=self.max_statements:
                raise StorageError(503,"STATEMENT_CAPACITY_REACHED")
            data=engine.statement(account_id,validator)
            m=data["message"]
            conn.execute("INSERT INTO iso_statements VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (m["messageId"],data["accountId"],minor(data["openingBalance"]),minor(data["closingBalance"]),
                          minor(data["totalDebits"]),minor(data["totalCredits"]),data["entryCount"],
                          m["referenceVersion"],dumps(m["document"]),m["xml"],utc_now()))
            return data
        return self._transaction(operation,request_id)
