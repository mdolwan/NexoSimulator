"""Transactional SQLite adapter for the private ISO 8583 domain engine.

The in-memory engine is reconstructed inside a SQLite transaction, never used
as fallback or retained between operations. The card balances, transaction
register, exact replay result, operation journal and audit are committed
together. Opening a database additionally replays the journal to cross-check
the materialized state. Only the explicit confirmed reset clears card data.
"""
import hashlib
import json
import re
from uuid import UUID

from app.storage import StorageError, dumps, minor, utc_now
from app.services import iso8583_codec as codec
from app.services.iso8583_simulator import (
    ISO8583Simulator, SimulatorError, CARD_DEFINITIONS, Transaction,
    MAX_REQUESTS, RESPONSE_MTIS, SCENARIOS, original_data, money,
)

PROTOCOL="ISO8583_SIMULATOR_DEMO"


def fail():
    raise StorageError(503,"DATABASE_INVARIANT_FAILED")


def key_for(message):
    f=message["fields"]
    return ("network",f["7"],f["11"]) if message["mti"]=="0800" else ("card",f["37"])


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def seed_session(conn):
    """Called only for new databases or the transactional v1 -> v2 migration."""
    engine=ISO8583Simulator()
    stamp=utc_now()
    conn.execute("INSERT INTO iso8583_session VALUES(1,?,?,?,?,?,?,?)",
                 (engine._session,0,0,0,1,stamp,stamp))
    for card_id,label,pan,state,opening in CARD_DEFINITIONS:
        conn.execute("INSERT INTO iso8583_cards VALUES(?,?,?,?,?,?,?)",
                     (card_id,pan,label,state,opening,opening,0))


def event_from_row(row):
    return {"action":row["action"],"rrn":row["rrn"],"originalRrn":row["original_rrn"],
            "mti":row["mti"],"amount":money(row["amount_minor"]) if row["amount_minor"] is not None else None,
            "responseCode":row["response_code"],"effect":row["effect"],"reason":row["reason"]}


def session_meta(engine):
    return (engine._session,engine._revision,engine._counter,
            engine._auth_counter,int(engine._link))


def card_state(engine):
    return {c.card_id:(c.posted,c.reserved) for c in engine._cards.values()}


def load_engine(conn,verify_journal=False):
    """Fail closed on an inconsistent persisted state. No silent reseed."""
    try:
        row=conn.execute("SELECT * FROM iso8583_session WHERE singleton=1").fetchone()
        if row is None or str(UUID(row["session_id"]))!=row["session_id"]:
            fail()
        engine=ISO8583Simulator()
        engine._session=row["session_id"];engine._revision=row["revision"]
        engine._counter=row["request_counter"];engine._auth_counter=row["authorization_counter"]
        engine._link=bool(row["network_online"])
        cards={r["card_id"]:r for r in conn.execute("SELECT * FROM iso8583_cards")}
        if set(cards)!=set(engine._cards):
            fail()
        for card_id,label,pan,state,opening in CARD_DEFINITIONS:
            r=cards[card_id];c=engine._cards[card_id]
            if (r["label"],r["demo_pan"],r["state"],r["opening_minor"])!=(label,pan,state,opening):
                fail()
            c.posted,c.reserved=r["posted_minor"],r["reserved_minor"]

        tx_revisions={}
        for r in conn.execute("SELECT * FROM iso8583_transactions ORDER BY created_revision"):
            c=engine._cards[r["card_id"]]
            t=Transaction(r["rrn"],r["mti"],r["original_data"],c.pan,r["amount_minor"],
                          r["authorization_code"],r["state"],r["parent_rrn"],r["capture_rrn"],
                          r["captured_minor"],r["refunded_minor"])
            if not re.fullmatch(r"DEMO[0-9]{8}",t.rrn) or not re.fullmatch(r"D[0-9]{5}",t.auth_code):
                fail()
            engine._transactions[t.rrn]=t
            engine._original_index[t.de90]=t.rrn
            tx_revisions[t.rrn]=r["created_revision"]
        for t in engine._transactions.values():
            if t.parent_rrn:
                parent=engine._transactions[t.parent_rrn]
                if (parent.mti,parent.state,parent.capture_rrn,parent.captured,parent.pan,parent.auth_code)!=(
                    "0100","CAPTURED",t.rrn,t.amount,t.pan,t.auth_code):
                    fail()
            if t.capture_rrn:
                child=engine._transactions[t.capture_rrn]
                if child.parent_rrn!=t.rrn:
                    fail()

        rows=conn.execute("SELECT * FROM iso8583_operations ORDER BY revision").fetchall()
        if len(rows)!=engine._revision or len(rows)>2*MAX_REQUESTS:
            fail()
        created=set()
        auth_count=0;network_online=True
        for seq,r in enumerate(rows,1):
            if r["revision"]!=seq:
                fail()
            event=event_from_row(r)
            engine._history.append(event)
            if r["action"]=="EXPIRY":
                t=engine._transactions[r["rrn"]]
                if t.state!="EXPIRED" or event!={"action":"EXPIRY","rrn":t.rrn,"originalRrn":t.rrn,"mti":None,
                    "amount":money(t.amount),"responseCode":None,"effect":"RELEASE","reason":"AUTHORIZATION_EXPIRED"}:
                    fail()
                continue
            if digest(r["result_json"])!=r["result_digest"]:
                fail()
            result=json.loads(r["result_json"])
            request=codec.decode(r["request_wire"])
            response=codec.decode(r["response_wire"])
            key=key_for(request)
            if (dumps(list(key))!=r["replay_key"] or key in engine._replays
                or result["request"]!=request or result["response"]!=response
                or result["sessionId"]!=engine._session or request["mti"]!=r["mti"]
                or response["mti"]!=RESPONSE_MTIS[r["mti"]]
                or response["fields"]["39"]!=r["response_code"]
                or result["responseCode"]!=r["response_code"]
                or result["decision"]!=("APPROVED" if r["response_code"]=="00" else "DECLINED")
                or result["scenario"]!=r["scenario"] or r["scenario"] not in SCENARIOS
                or result["action"]!=r["action"] or result["originalRrn"]!=r["original_rrn"]
                or result["effect"]!=r["effect"] or result["reason"]!=r["reason"]
                or request["fields"].get("37")!=r["rrn"]
                or (int(request["fields"]["4"]) if "4" in request["fields"] else None)!=r["amount_minor"]):
                fail()
            if r["response_code"]=="00" and r["action"] in {"AUTHORIZE","PURCHASE","CAPTURE"}:
                t=engine._transactions[r["rrn"]]
                if (t.rrn in created or tx_revisions[t.rrn]!=seq or t.de90!=original_data(request["mti"],request["fields"])
                    or t.pan!=request["fields"]["2"] or t.amount!=int(request["fields"]["4"])
                    or t.auth_code!=response["fields"]["38"]):
                    fail()
                created.add(t.rrn)
            if r["response_code"]=="00" and r["action"] in {"AUTHORIZE","PURCHASE","REFUND"}:
                auth_count+=1
                if response["fields"]["38"]!=f"D{auth_count:05d}":
                    fail()
            if r["effect"]=="NETWORK_ON":network_online=True
            if r["effect"]=="NETWORK_OFF":network_online=False
            if result["networkOnline"]!=network_online:
                fail()
            engine._replays[key]=((r["request_wire"],r["scenario"]),result)
        if (created!=set(engine._transactions) or len(engine._replays)>MAX_REQUESTS
            or auth_count!=engine._auth_counter or network_online!=engine._link):
            fail()
        for c in engine._cards.values():
            engine._validate_balances(engine._transactions,c.pan,c.posted,c.reserved)
        if verify_journal:
            # Independent reconstruction of every original decision under the
            # current deterministic domain rules; preparation counters are
            # separate and do not affect decisions or state reconstruction.
            rebuilt=ISO8583Simulator();rebuilt._session=engine._session
            for r in rows:
                if r["action"]=="EXPIRY":
                    result=rebuilt.expire(rebuilt._session,r["rrn"])
                    if result["replayed"]:fail()
                else:
                    result=rebuilt.send(rebuilt._session,r["request_wire"],r["scenario"])
                    if result["replayed"] or {k:v for k,v in result.items() if k not in {"replayed","session"}}!=json.loads(r["result_json"]):
                        fail()
            if (card_state(rebuilt)!=card_state(engine) or rebuilt._transactions!=engine._transactions
                or rebuilt._history!=engine._history or rebuilt._revision!=engine._revision
                or rebuilt._auth_counter!=engine._auth_counter or rebuilt._link!=engine._link):
                fail()
        return engine
    except StorageError:
        raise
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,RuntimeError,SimulatorError):
        fail()


def transaction_values(t,engine):
    c=engine._by_pan[t.pan]
    return (t.rrn,t.mti,t.de90,c.card_id,t.amount,t.auth_code,t.state,t.parent_rrn,
            t.capture_rrn,t.captured,t.refunded)


def durable(data):
    # Domain engine's pure snapshot is VOLATILE. Only the committed adapter
    # advertises SQLite persistence; original decisions themselves are unchanged.
    if "persistence" in data:
        data["persistence"]="SQLITE"
        for index,event in enumerate(data.get("recentOperations",[])):
            event["revision"]=data["revision"]-index
    if "session" in data:
        durable(data["session"])
    return data


class PersistentISO8583Simulator:
    def __init__(self,database):
        self.database=database

    def snapshot(self):
        if self.database is None:
            raise StorageError()
        with self.database.transaction() as conn:
            return durable(load_engine(conn).snapshot())

    def operation(self,session_id,revision):
        """Read a saved decision; does not execute or re-audit the operation."""
        if self.database is None:
            raise StorageError()
        with self.database.transaction() as conn:
            engine=load_engine(conn)
            engine._require_session(session_id)
            r=conn.execute("SELECT * FROM iso8583_operations WHERE revision=?",(revision,)).fetchone()
            if r is None or r["replay_key"] is None:
                raise SimulatorError("ISO8583_SIMULATOR_OPERATION_NOT_FOUND",404)
            return {"sessionId":engine._session,"revision":revision,"recordedAt":r["created_at"],
                    "decision":json.loads(r["result_json"]),"simulation":True}

    def _save(self,conn,engine,before_meta,before_cards,before_txs,before_history,before_keys,reset=False):
        stamp=utc_now()
        if reset:
            conn.execute("DELETE FROM iso8583_operations")
            conn.execute("DELETE FROM iso8583_transactions")
        for card_id,c in engine._cards.items():
            state=(c.posted,c.reserved)
            if before_cards[card_id]!=state:
                conn.execute("UPDATE iso8583_cards SET posted_minor=?,reserved_minor=? WHERE card_id=?",
                             (*state,card_id))
        if not reset:
            for rrn,t in engine._transactions.items():
                if rrn not in before_txs:
                    conn.execute("INSERT INTO iso8583_transactions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (*transaction_values(t,engine),engine._revision,stamp,stamp))
                elif before_txs[rrn]!=t:
                    conn.execute("""UPDATE iso8583_transactions SET state=?,capture_rrn=?,captured_minor=?,
                                    refunded_minor=?,updated_at=? WHERE rrn=?""",
                                 (t.state,t.capture_rrn,t.captured,t.refunded,stamp,rrn))
            if len(engine._history)!=before_history:
                if len(engine._history)!=before_history+1:
                    fail()
                event=engine._history[-1]
                extra_keys=set(engine._replays)-before_keys
                if event["action"]=="EXPIRY":
                    if extra_keys:fail()
                    replay_key,scenario,wire,reply,body,sha=(None,)*6
                else:
                    if len(extra_keys)!=1:fail()
                    key=extra_keys.pop()
                    (wire,scenario),result=engine._replays[key]
                    replay_key=dumps(list(key));reply=result["response"]["wire"]
                    body=dumps(result);sha=digest(body)
                conn.execute("""INSERT INTO iso8583_operations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (engine._revision,replay_key,event["action"],event["rrn"],event["originalRrn"],event["mti"],
                     minor(event["amount"]) if event["amount"] is not None else None,
                     event["responseCode"],event["effect"],event["reason"],scenario,wire,reply,body,sha,stamp))
        if reset:
            conn.execute("""UPDATE iso8583_session SET session_id=?,revision=?,request_counter=?,authorization_counter=?,
                            network_online=?,created_at=?,updated_at=? WHERE singleton=1""",(*session_meta(engine),stamp,stamp))
        elif session_meta(engine)!=before_meta:
            conn.execute("""UPDATE iso8583_session SET session_id=?,revision=?,request_counter=?,authorization_counter=?,
                            network_online=?,updated_at=? WHERE singleton=1""",(*session_meta(engine),stamp))

    def _mutate(self,action,request_id,callback):
        if self.database is None:
            raise StorageError()
        with self.database.transaction(write=True) as conn:
            engine=load_engine(conn)
            before_meta=session_meta(engine);before_cards=card_state(engine)
            before_txs=engine._transactions.copy();before_history=len(engine._history)
            before_keys=set(engine._replays)
            result=callback(engine)
            self._save(conn,engine,before_meta,before_cards,before_txs,before_history,before_keys,reset=action=="reset")
            if action=="send":
                outcome=("REPLAY_" if result["replayed"] else "DECISION_")+result["responseCode"]
            elif action=="expire":
                outcome="EXPIRY_REPLAY" if result["replayed"] else "AUTHORIZATION_EXPIRED"
            else:
                outcome="SESSION_RESET" if action=="reset" else "REQUEST_PREPARED"
            self.database.add_audit(conn,PROTOCOL,request_id,outcome,200)
            return durable(result)

    def prepare(self,session_id,mti,card_id=None,amount=None,network_code=None,original_rrn=None,linked_action=None,request_id=None,emv_data=None):
        return self._mutate("prepare",request_id,lambda e:e.prepare(session_id,mti,card_id,amount,network_code,original_rrn,linked_action,emv_data))

    def send(self,session_id,wire,scenario="normal",request_id=None):
        return self._mutate("send",request_id,lambda e:e.send(session_id,wire,scenario))

    def expire(self,session_id,original_rrn,request_id=None):
        return self._mutate("expire",request_id,lambda e:e.expire(session_id,original_rrn))

    def reset(self,session_id,request_id=None):
        return self._mutate("reset",request_id,lambda e:e.reset(session_id))
