"""Cycle ISO 20022 de démonstration ; journal comptable atomique en mémoire."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
import json
import re
from threading import RLock
from uuid import uuid4

from app.models import IsoRequest
from app.services.business_validator import BusinessError, demo_iban, validate_iso
from app.services import iso_flow_messages as msg

ZERO=Decimal("0.00")
ACCOUNTS={"DEMO-A":demo_iban("00000000001"),"DEMO-B":demo_iban("00000000002")}
OPENING={ACCOUNTS["DEMO-A"]:Decimal("1000.00"),ACCOUNTS["DEMO-B"]:Decimal("500.00")}
SCENARIOS=frozenset({"accept","reject_at_bank"})
DEMO_ID=re.compile(r"DEMO-[A-Z0-9-]{1,30}\Z")
DEMO_NAME=re.compile(r"DEMO [A-Z0-9 -]{1,60}\Z")
FLOW_ID=re.compile(r"FLOW-[0-9a-f]{32}\Z")

class IsoFlowError(Exception):
    def __init__(self,status,code):
        self.status,self.code=status,code
        super().__init__(code)

@dataclass
class Transfer:
    block:str
    instr:str
    e2e:str
    debtor:str
    creditor:str
    debtor_name:str
    creditor_name:str
    amount:Decimal
    txid:str
    uetr:str
    status:str="ACCP"
    reason:str|None=None

@dataclass(frozen=True)
class Entry:
    account:str
    amount:Decimal
    direction:str
    date:str
    entry_id:str
    e2e:str
    txid:str
    uetr:str

@dataclass
class Flow:
    flow_id:str
    msgid:str
    fingerprint:str
    transfers:list[Transfer]
    stage:str="ACCEPTED"
    pacs_id:str|None=None
    messages:list[dict]=field(default_factory=list)
    actions:dict[str,str]=field(default_factory=dict)

def amount_text(amount):
    return format(amount,".2f")

def fingerprint(payload,scenario):
    def normalize(v):
        if isinstance(v,Decimal): return format(v.normalize(),"f")
        if isinstance(v,dict): return {k:normalize(x) for k,x in v.items()}
        if isinstance(v,list): return [normalize(x) for x in v]
        return v
    canonical=json.dumps([normalize(payload.model_dump(by_alias=True,exclude_none=True)),scenario],
                         sort_keys=True,separators=(",",":"))
    return sha256(canonical.encode()).hexdigest()

def validate_demo(payload:IsoRequest):
    validate_iso(payload)
    g=payload.CstmrCdtTrfInitn
    if not DEMO_ID.fullmatch(g.GrpHdr.MsgId) or not DEMO_NAME.fullmatch(g.GrpHdr.InitgPty.Nm):
        raise BusinessError("ISO_DEMO_IDENTIFIERS_ONLY")
    if g.GrpHdr.NbOfTxs>50:
        raise BusinessError("ISO_BATCH_LIMIT")
    instr=set()
    for block in g.PmtInf:
        if not DEMO_ID.fullmatch(block.PmtInfId) or not DEMO_NAME.fullmatch(block.Dbtr.Nm):
            raise BusinessError("ISO_DEMO_IDENTIFIERS_ONLY")
        for t in block.CdtTrfTxInf:
            if not all(DEMO_ID.fullmatch(x) for x in (t.PmtId.InstrId,t.PmtId.EndToEndId)) or not DEMO_NAME.fullmatch(t.Cdtr.Nm):
                raise BusinessError("ISO_DEMO_IDENTIFIERS_ONLY")
            if t.PmtId.InstrId in instr:
                raise BusinessError("ISO_DUPLICATE_INSTRUCTION")
            instr.add(t.PmtId.InstrId)
            if block.DbtrAcct.Id.IBAN==t.CdtrAcct.Id.IBAN:
                raise BusinessError("ISO_SAME_ACCOUNT")
            if t.Amt.InstdAmt.currency!="EUR":
                raise BusinessError("ISO_EUR_ONLY")

class IsoFlowEngine:
    """Un processus, sans persistance, sans exécution bancaire."""
    def __init__(self,max_flows=100,max_transfers=1000):
        self.max_flows=max_flows
        self.max_transfers=max_transfers
        self._lock=RLock()
        self._flows={}
        self._by_msg={}
        self._e2e=set()
        self._balances=OPENING.copy()
        self._entries=[]
        self._session_date=msg.now()[:10]

    @staticmethod
    def _append(flow,record,validator):
        validator(record)
        flow.messages.append(record)

    @staticmethod
    def _view(flow,replayed=False):
        sums=lambda states:sum((t.amount for t in flow.transfers if t.status in states),ZERO)
        return {"flowId":flow.flow_id,"originalMessageId":flow.msgid,"stage":flow.stage,
                "replayed":replayed,"summary":{"currency":"EUR","transactionCount":len(flow.transfers),
                    "requestedAmount":amount_text(sums({"ACCP","PDNG","ACSC","RJCT"})),
                    "settledAmount":amount_text(sums({"ACSC"})),
                    "rejectedAmount":amount_text(sums({"RJCT"})),
                    "openAmount":amount_text(sums({"ACCP","PDNG"})),
                    "counts":dict(Counter(t.status for t in flow.transfers))},
                "transfers":[{"endToEndId":t.e2e,"instructionId":t.instr,"status":t.status,
                              "amount":amount_text(t.amount),"currency":"EUR",
                              "interbankTransactionId":t.txid if flow.pacs_id else None,
                              "uetr":t.uetr if flow.pacs_id else None,"reason":t.reason}
                             for t in flow.transfers],
                "messages":deepcopy(flow.messages)}

    def submit(self,payload,scenario,validator,request_id=None):
        if scenario not in SCENARIOS:
            raise IsoFlowError(400,"INVALID_SCENARIO")
        validate_demo(payload)
        group=payload.CstmrCdtTrfInitn
        mid=group.GrpHdr.MsgId
        digest=fingerprint(payload,scenario)
        with self._lock:
            if mid in self._by_msg:
                old=self._flows[self._by_msg[mid]]
                if old.fingerprint!=digest:
                    raise IsoFlowError(409,"ISO_MESSAGE_ID_CONFLICT")
                return self._view(old,True)
            if len(self._flows)>=self.max_flows or len(self._e2e)+group.GrpHdr.NbOfTxs>self.max_transfers:
                raise IsoFlowError(503,"ISO_CAPACITY_REACHED")
            transfers=[]
            for block in group.PmtInf:
                for t in block.CdtTrfTxInf:
                    if t.PmtId.EndToEndId in self._e2e:
                        raise IsoFlowError(409,"ISO_END_TO_END_CONFLICT")
                    transfers.append(Transfer(block.PmtInfId,t.PmtId.InstrId,t.PmtId.EndToEndId,
                            block.DbtrAcct.Id.IBAN,t.CdtrAcct.Id.IBAN,block.Dbtr.Nm,t.Cdtr.Nm,
                            t.Amt.InstdAmt.value,msg.new_id("TX"),str(uuid4())))
            flow=Flow("FLOW-"+uuid4().hex,mid,digest,transfers)
            if scenario=="reject_at_bank":
                flow.stage="REJECTED"
                for t in transfers: t.status,t.reason="RJCT","MS03"
            self._append(flow,msg.record("pain.001",mid,payload.model_dump(by_alias=True,exclude_none=True),
                                        "Client","Banque du donneur d'ordre"),validator)
            self._append(flow,msg.pain002(flow),validator)
            self._flows[flow.flow_id]=flow
            self._by_msg[mid]=flow.flow_id
            self._e2e.update(t.e2e for t in transfers)
            return self._view(flow)

    def _find(self,flow_id):
        if not FLOW_ID.fullmatch(flow_id) or flow_id not in self._flows:
            raise IsoFlowError(404,"ISO_FLOW_NOT_FOUND")
        return self._flows[flow_id]

    def get(self,flow_id,request_id=None):
        with self._lock: return self._view(self._find(flow_id))

    def advance(self,flow_id,command,validator,request_id=None):
        with self._lock:
            original=self._find(flow_id)
            if command.ActionID in original.actions:
                if original.actions[command.ActionID]!=command.Action:
                    raise IsoFlowError(409,"ISO_ACTION_ID_CONFLICT")
                return self._view(original,True)
            # Préparation d'un état candidat ; aucun débit si validation XSD échoue.
            flow=deepcopy(original)
            balances=self._balances.copy()
            entries=[]
            action=command.Action
            if action=="dispatch" and flow.stage=="ACCEPTED":
                flow.pacs_id=msg.new_id("PC08")
                flow.stage="DISPATCHED"
                self._append(flow,msg.pacs008(flow),validator)
                for t in flow.transfers: t.status="PDNG"
                self._append(flow,msg.pacs002(flow),validator)
                self._append(flow,msg.pain002(flow),validator)
            elif action in {"settle","reject","partial"} and flow.stage=="DISPATCHED":
                if action=="partial" and len(flow.transfers)<2:
                    raise IsoFlowError(409,"ISO_PARTIAL_REQUIRES_MULTIPLE")
                date=msg.now()[:10]
                for i,t in enumerate(flow.transfers):
                    if action=="reject" or (action=="partial" and i>0):
                        t.status,t.reason="RJCT","MS03"
                    elif balances[t.debtor]<t.amount:
                        t.status,t.reason="RJCT","AM04"
                    else:
                        t.status,t.reason="ACSC",None
                        balances[t.debtor]-=t.amount
                        balances[t.creditor]+=t.amount
                        entries.extend([Entry(t.debtor,t.amount,"DBIT",date,msg.new_id("ENT"),t.e2e,t.txid,t.uetr),
                                        Entry(t.creditor,t.amount,"CRDT",date,msg.new_id("ENT"),t.e2e,t.txid,t.uetr)])
                states={t.status for t in flow.transfers}
                flow.stage="SETTLED" if states=={"ACSC"} else "REJECTED" if states=={"RJCT"} else "PARTIAL"
                self._append(flow,msg.pacs002(flow),validator)
                self._append(flow,msg.pain002(flow),validator)
                if entries: self._append(flow,msg.camt054(entries),validator)
            else:
                raise IsoFlowError(409,"ISO_INVALID_TRANSITION")
            flow.actions[command.ActionID]=action
            self._flows[flow_id]=flow
            self._balances=balances
            self._entries.extend(entries)
            return self._view(flow)

    def statement(self,account_id,validator,request_id=None):
        if account_id not in ACCOUNTS:
            raise IsoFlowError(404,"ISO_ACCOUNT_NOT_FOUND")
        iban=ACCOUNTS[account_id]
        with self._lock:
            entries=[e for e in self._entries if e.account==iban]
            doc=msg.camt053(iban,OPENING[iban],self._balances[iban],entries,self._session_date)
            validator(doc)
            debits=sum((e.amount for e in entries if e.direction=="DBIT"),ZERO)
            credits=sum((e.amount for e in entries if e.direction=="CRDT"),ZERO)
            return {"accountId":account_id,"currency":"EUR","openingBalance":amount_text(OPENING[iban]),
                    "closingBalance":amount_text(self._balances[iban]),"totalDebits":amount_text(debits),
                    "totalCredits":amount_text(credits),"entryCount":len(entries),"message":doc}
