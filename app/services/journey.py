"""End-to-end card -> private NEXO/ISO 8583 journey, with explicit purchase.

The existing card labs execute deterministic synthetic commands on isolated
objects. Drafts are volatile and immutable; the gateway remains the sole
financial writer and durable idempotency boundary. No new SQLite table.
Recorded NEXO/ISO exchanges are read verbatim; the RF/APDU portion can be
regenerated from the reserved v1 demonstration namespace and is labelled
as such, not represented as a recorded physical trace.
"""
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass
import json
import re
from threading import RLock
import time
from uuid import uuid4

from app.gateway_models import GatewayRequest
from app.services import smartcard as sc, contactless as cl, emv_tlv as emv
from app.services.gateway import Gateway, canonical, record_view, verify_gateway, snapshot as gateway_snapshot
from app.services.iso8583_simulator import MAX_AMOUNT_MINOR, SimulatorError, money, parse_amount
from app.services.persistent_iso8583 import load_engine
from app.storage import StorageError, utc_now

PROTOCOL="PAYMENT_JOURNEY_DEMO"
PROFILE="DEMO_JOURNEY_V1"
SALE_ID="DEMO-JOURNEY-V1"
POI_BY_MODE={"contact":"DEMO-JOURNEY-CONTACT","contactless":"DEMO-JOURNEY-NFC"}
MODE_BY_POI={v:k for k,v in POI_BY_MODE.items()}
MODES={"contact":"Carte à contact (ISO 7816)","contactless":"Carte sans contact (ISO 14443 Type A)",
       "no_card":"Sans contact : aucune carte","collision":"Sans contact : collision (arrêt pédagogique)"}
MAX_DRAFTS=64
IDLE_SECONDS=3600
MAX_HISTORY=30
MESSAGES={
    "JOURNEY_NOT_FOUND":"Parcours non enregistré ou brouillon expiré. Vérifiez l’historique avant de créer un nouvel achat.",
    "JOURNEY_NOT_READY":"Le parcours carte est interrompu ; aucune demande financière ne peut être envoyée.",
    "JOURNEY_AMOUNT_LIMIT":"Montant de l’achat limité à 5000 EUR dans le profil démo.",
    "JOURNEY_CARD_FLOW_ERROR":"Le parcours carte fictif n’a pas atteint GENERATE AC.",
    "JOURNEY_TRACE_MISMATCH":"Les données de la décision conservée ne correspondent pas au profil de parcours v1.",
}

class JourneyError(ValueError):
    def __init__(self,code,status=400):
        super().__init__(code);self.code=code;self.status=status


def step(actor,protocol,name,result,request=None,response=None,detail=""):
    return {"actor":actor,"protocol":protocol,"name":name,"result":result,
            "request":request,"response":response,"detail":detail}


def card_steps(mode,minor):
    """Run real state machines without a database or shared card session."""
    amount=money(minor)
    steps=[step("POS","NEXO","Montant saisi","OK",{"amount":amount,"currency":"EUR"},
                detail="Le terminal prépare le contexte d’achat fictif.")]
    if mode=="contact":
        c=sc.VirtualCard()
        steps.append(step("Carte","ISO 7816","ATR","OK",response=sc.decode_atr(sc.ATR),
                          detail="Carte virtuelle sous tension ; aucun lecteur connecté."))
        for action in ("select","gpo","read_record","generate_ac"):
            h=c.prepare(action,amount_minor=f"{minor:012d}",currency="978") if action=="gpo" else c.prepare(action)
            e=c.exchange(c.revision,h)["exchange"]
            steps.append(step("Terminal ↔ Carte","APDU",e["name"],e["sw"],e["command"],e["response"],e["response"]["label"]))
            if e["sw"]!="9000":raise JourneyError("JOURNEY_CARD_FLOW_ERROR",500)
        export=c.snapshot()["emv"]
    else:
        f=cl.VirtualField({"contactless":"single","no_card":"empty","collision":"collision"}[mode])
        for action in ("reqa","anticollision","select_uid","rats","ppse","select_aid","gpo","read_record","generate_ac"):
            p=f.prepare(action,amount_minor=f"{minor:012d}",currency="978") if action=="gpo" else f.prepare(action)
            if p["layer"]=="RF":
                frm=p["frame"];e=f.rf_exchange(f.revision,frm["hex"],frm["bitLength"])["exchange"]
            else:
                e=f.apdu_exchange(f.revision,p["apdu"])["exchange"]
            detail=cl.RESULTS[e["result"]]
            if e["detail"] is not None:
                # The structured response includes the useful collision/ATS metadata.
                response={"frame":e["response"],"detail":e["detail"]}
            else:response=e["response"]
            steps.append(step("Terminal ↔ Carte","ISO 14443" if e["layer"]=="RF" else "APDU",
                              e["name"],e["sw"] or e["result"],e["request"],response,detail))
            if e["result"] in ("NO_CARD","COLLISION"):
                steps.append(step("Terminal","Local","Parcours interrompu","BLOCKED",
                    detail="Aucune demande NEXO ou ISO 8583 envoyée. La collision est un arrêt pédagogique de ce parcours."))
                return steps,None,e["result"]
            if e["result"]!="OK":raise JourneyError("JOURNEY_CARD_FLOW_ERROR",500)
        export=f.snapshot()["emv"]
    if not export or not export["de55Ready"]:
        raise JourneyError("JOURNEY_CARD_FLOW_ERROR",500)
    emv.validate_de55(export["hex"],f"{minor:012d}","978")
    steps.append(step("Terminal","EMV / BER-TLV","Assembler DE55","OK",response=export,
                      detail="12 tags synthétiques. 9F26 fixe, aucun contrôle cryptographique."))
    return steps,export,None


def build_payload(sid,jid,mode,card_id,amount,scenario,export,stamp):
    return GatewayRequest.model_validate({
        "sessionId":sid,"cardId":card_id,"scenario":scenario,"emvData":export["hex"],
        "nexo":{"SaleToPOIRequest":{
            "MessageHeader":{"ProtocolVersion":"3.1","MessageClass":"Service","MessageCategory":"Payment",
                             "MessageType":"Request","ServiceID":jid[:10],"SaleID":SALE_ID,"POIID":POI_BY_MODE[mode]},
            "PaymentRequest":{"SaleData":{"SaleTransactionID":{"TransactionID":"TX-JNY-"+jid,"TimeStamp":stamp}},
                              "PaymentTransaction":{"AmountsReq":{"Currency":"EUR","RequestedAmount":amount}},
                              "PaymentData":{"PaymentType":"Normal"}}}}})


def preview(sid,jid,mode,card_id,amount,scenario,stamp,validate=None):
    minor=parse_amount(amount)
    if minor>MAX_AMOUNT_MINOR:raise JourneyError("JOURNEY_AMOUNT_LIMIT")
    amount=money(minor)
    steps,export,blocked=card_steps(mode,minor)
    payload=None
    if export:
        payload=build_payload(sid,jid,mode,card_id,amount,scenario,export,stamp)
        if validate is not None:validate(payload)
        steps.append(step("POS → Passerelle","NEXO","PaymentRequest","READY",
                          request=payload.nexo.model_dump(mode="json",exclude_none=True),
                          detail="Préparation seule. Le champ DE55 est transmis au moteur lors de l’envoi explicite. Le STAN/RRN sera attribué à ce moment."))
    view={"profile":PROFILE,"journeyId":jid,"sessionId":sid,"createdAt":stamp,"mode":mode,
          "cardId":card_id,"amount":amount,"currency":"EUR","scenario":scenario,
          "status":"BLOCKED" if blocked else "READY","blockReason":blocked,
          "canSend":payload is not None,"canReplay":False,"traceSource":"LIVE_VIRTUAL",
          "steps":steps,"emv":export,"gatewayRequest":payload.model_dump(mode="json",exclude_none=True) if payload else None,
          "decision":None,"replayed":False,"simulation":True}
    return view,payload


def complete(view,record,*,loaded=False):
    """Append the actual gateway/ISO decision, preserving original balances."""
    out=deepcopy(view);iso=record["iso8583"];c=record["correlation"]
    out.update(status=iso["decision"],canSend=False,canReplay=True,recordedAt=record["recordedAt"],
               revision=record["revision"],replayed=record["replayed"],readOnly=loaded)
    if loaded:out["traceSource"]="RECONSTRUCTED_VIRTUAL"
    steps=out["steps"]
    # Preserve the exact canonical NEXO request, not the decimal formatting
    # of the rebuilt preview. Financial trace comes directly from storage.
    out["gatewayRequest"]=record["request"]
    steps[-1]["request"]=record["request"]["nexo"]
    steps[-1]["result"]="SENT"
    steps[-1]["detail"]="Demande NEXO conservée par la passerelle ; une seule décision ISO."
    steps.append(step("Passerelle → Acquéreur","ISO 8583","0200","SENT",request=iso["request"],
                 detail="Conversion réelle du profil privé : DE4, DE11, DE37, DE49, DE55."))
    # The existing ISO trace ends with acquirer return validation and terminal
    # outcome. Position the actual wire response and NEXO result between them
    # to present a coherent, logical educational chronology.
    for t in iso["trace"][:-2]:
        steps.append(step(t["actor"],"ISO 8583","Traitement","TRACE",detail=t["detail"]))
    steps.append(step("Acquéreur → Passerelle","ISO 8583","0210",iso["responseCode"],response=iso["response"],
                      detail=iso["reason"]))
    t=iso["trace"][-2]
    steps.append(step(t["actor"],"ISO 8583","Traitement","TRACE",detail=t["detail"]))
    nexo_result=record["nexoResponse"]["SaleToPOIResponse"]["PaymentResponse"]["Response"]["Result"]
    steps.append(step("Passerelle → POS","NEXO","PaymentResponse",nexo_result,
                      response=record["nexoResponse"],detail="Réponse NEXO fondée sur le DE39 de la décision enregistrée."))
    t=iso["trace"][-1]
    steps.append(step(t["actor"],"ISO 8583","Résultat terminal","TRACE",detail=t["detail"]))
    steps.append(step("Registre","SQLite","Décision durable",iso["effect"],request=iso["before"],response=iso["after"],
                      detail="Impact original enregistré. Une lecture ou un rejeu n’ajoute aucun effet financier."))
    out["decision"]={"revision":record["revision"],"recordedAt":record["recordedAt"],"responseCode":iso["responseCode"],
                     "reason":iso["reason"],"effect":iso["effect"],"before":iso["before"],"after":iso["after"],
                     "correlation":c,"nexoResult":nexo_result,"requestMti":iso["request"]["mti"],
                     "responseMti":iso["response"]["mti"],"replayed":record["replayed"]}
    return out


def marker(row):
    """Identify v1 journey payments from existing reserved NEXO identifiers."""
    if row["category"]!="Payment" or row["sale_id"]!=SALE_ID or row["poi_id"] not in MODE_BY_POI:
        return None
    tx=row["sale_transaction_id"] or ""
    if not re.fullmatch(r"TX-JNY-[A-F0-9]{24}",tx) or row["service_id"]!=tx[7:17]:
        return None
    return tx[7:],MODE_BY_POI[row["poi_id"]]


def history_item(row):
    found=marker(row)
    if found is None:return None
    jid,mode=found
    p=json.loads(row["request_json"])
    a=p["nexo"]["SaleToPOIRequest"]["PaymentRequest"]["PaymentTransaction"]["AmountsReq"]
    # Gateway verification already checks canonical request/decision/hash.
    # Require the fixed v1 card export before listing a journey record.
    if p.get("emvData") is None:return None
    minor=parse_amount(a["RequestedAmount"])
    if minor>MAX_AMOUNT_MINOR or a["Currency"]!="EUR":return None
    if p["emvData"]!=emv.example(f"{minor:012d}","978")["hex"]:return None
    return {"revision":row["revision"],"journeyId":jid,"mode":mode,"amount":money(minor),
            "currency":"EUR","cardId":p["cardId"],"scenario":p["scenario"],"rrn":row["rrn"],
            "serviceId":row["service_id"],"responseCode":row["response_code"],"recordedAt":row["created_at"]}


def history(database):
    if database is None:raise StorageError()
    with database.transaction() as conn:
        eng=load_engine(conn);rows=verify_gateway(conn,eng);state=gateway_snapshot(conn,eng,rows)
        all_items=[item for row in reversed(rows) if (item:=history_item(row)) is not None]
        return {"sessionId":state["sessionId"],"networkOnline":state["networkOnline"],"cards":state["cards"],
                "operationCount":len(all_items),"recent":all_items[:MAX_HISTORY],"modes":MODES,
                "maxAmountEUR":money(MAX_AMOUNT_MINOR),"simulation":True,"persistence":"SQLITE"}


def saved(database,sid,revision):
    if database is None:raise StorageError()
    with database.transaction() as conn:
        eng=load_engine(conn);eng._require_session(sid)
        rows=verify_gateway(conn,eng)
        row=next((r for r in rows if r["revision"]==revision),None)
        item=history_item(row) if row is not None else None
        if not item:raise JourneyError("JOURNEY_NOT_FOUND",404)
        return item,record_view(row,eng)


def reconstruct(item,record):
    p=GatewayRequest.model_validate(record["request"])
    stamp=p.nexo.SaleToPOIRequest.PaymentRequest.SaleData.SaleTransactionID.TimeStamp
    view,expected=preview(record["sessionId"],item["journeyId"],item["mode"],item["cardId"],
                          item["amount"],item["scenario"],stamp)
    if expected is None or canonical(expected)!=canonical(p):
        raise JourneyError("JOURNEY_TRACE_MISMATCH",409)
    view["traceSource"]="RECONSTRUCTED_VIRTUAL"
    return view,p


@dataclass
class Draft:
    view:dict
    payload:GatewayRequest|None
    last_used:float


class JourneyLab:
    def __init__(self):
        self._lock=RLock();self._drafts=OrderedDict()

    def _prune(self):
        now=time.monotonic()
        for jid in list(self._drafts):
            if now-self._drafts[jid].last_used>=IDLE_SECONDS:del self._drafts[jid]

    def prepare(self,database,request,validate):
        # Check the immutable financial-session reference before card work.
        state=Gateway(database).snapshot()
        if request.sessionId!=state["sessionId"]:
            raise SimulatorError("ISO8583_SESSION_CHANGED",409)
        jid=uuid4().hex[:24].upper()
        view,payload=preview(request.sessionId,jid,request.mode,request.cardId,request.amount,
                             request.scenario,utc_now(),validate)
        with self._lock:
            self._prune()
            if len(self._drafts)>=MAX_DRAFTS:self._drafts.popitem(last=False)
            self._drafts[jid]=Draft(deepcopy(view),payload,time.monotonic())
        return view

    def send(self,database,sid,jid,validate,request_id=None):
        with self._lock:
            self._prune();draft=self._drafts.get(jid)
            if draft is None or draft.view["sessionId"]!=sid:raise JourneyError("JOURNEY_NOT_FOUND",404)
            if draft.payload is None:raise JourneyError("JOURNEY_NOT_READY",409)
            draft.last_used=time.monotonic();self._drafts.move_to_end(jid)
            view=deepcopy(draft.view);payload=draft.payload.model_copy(deep=True)
        validate(payload)
        # Atomic transaction and persistent replay already implemented in Gateway.
        record=Gateway(database).send(payload,request_id)
        return complete(view,record)

    def read(self,database,sid,revision):
        item,record=saved(database,sid,revision);view,_=reconstruct(item,record)
        return complete(view,record,loaded=True)

    def replay(self,database,sid,revision,validate,request_id=None):
        item,record=saved(database,sid,revision);view,payload=reconstruct(item,record)
        validate(payload)
        # A reset invalidates sid. Even if another request races after read,
        # Gateway requires the same sid and matches its canonical fingerprint.
        result=Gateway(database).send(payload,request_id)
        if not result["replayed"]:raise JourneyError("JOURNEY_TRACE_MISMATCH",500)
        return complete(view,result)
