"""Private NEXO -> ISO 8583 bridge; one shared card ledger, one SQL commit.

No legacy Retailer balance mutation, no network connection. Each translated
operation is linked to exactly one recorded ISO decision. A replay returns the
original NEXO/ISO decision; current balances are read separately.
"""
import json
from uuid import uuid4

from app.gateway_models import GatewayRequest
from app.services.business_validator import check_amount
from app.services.retailer_engine import envelope, result
from app.services.persistent_iso8583 import (
    PersistentISO8583Simulator, card_state, digest, fail, load_engine, session_meta,
)
from app.services.iso8583_simulator import MAX_AMOUNT_MINOR, money, CARD_DEFINITIONS
from app.storage import StorageError, dumps, utc_now

PROTOCOL="NEXO_ISO8583_GATEWAY_DEMO"
PAN_BY_CARD={x[0]:x[2] for x in CARD_DEFINITIONS}
ERRORS={"05":"Refusal","12":"NotAllowed","13":"NotAllowed","14":"Refusal",
        "51":"Refusal","54":"Refusal","91":"Unavailable","96":"Unavailable"}
STATES={"DEBITED":"APPROVED","PARTIALLY_REFUNDED":"PARTIALLY_REFUNDED",
        "REFUNDED":"REFUNDED","REVERSED":"REVERSED"}

class GatewayError(Exception):
    def __init__(self,status,code):
        super().__init__(code);self.status,self.code=status,code


def canonical(payload):
    data=payload.model_dump(mode="json",exclude_none=True)
    req=data["nexo"]["SaleToPOIRequest"]
    if "PaymentRequest" in req:
        req["PaymentRequest"]["PaymentTransaction"]["AmountsReq"]["RequestedAmount"]=format(
            payload.nexo.SaleToPOIRequest.PaymentRequest.PaymentTransaction.AmountsReq.RequestedAmount.normalize(),"f")
    if "ReversalRequest" in req and "ReversedAmount" in req["ReversalRequest"]:
        req["ReversalRequest"]["ReversedAmount"]=format(
            payload.nexo.SaleToPOIRequest.ReversalRequest.ReversedAmount.normalize(),"f")
    return dumps(data)


def payment_fields(payload):
    req=payload.nexo.SaleToPOIRequest
    a=req.PaymentRequest.PaymentTransaction.AmountsReq
    return (req.PaymentRequest.SaleData.SaleTransactionID.TransactionID,a.RequestedAmount,a.Currency)


def check_eur(amount,currency="EUR"):
    if currency!="EUR":
        raise GatewayError(400,"GATEWAY_EUR_ONLY")
    check_amount(amount,"EUR")
    if amount*100>MAX_AMOUNT_MINOR:
        # Keep the canonical demo profile bounded before translation.
        raise GatewayError(400,"GATEWAY_AMOUNT_LIMIT")
    return format(amount,".2f")


def request_shape(payload):
    req=payload.nexo.SaleToPOIRequest
    category=req.MessageHeader.MessageCategory
    if category=="Payment":
        if payload.cardId is None:
            raise GatewayError(400,"GATEWAY_CARD_REQUIRED")
        sale_tx,amount,currency=payment_fields(payload)
        return "0200",check_eur(amount,currency),sale_tx
    if category=="Reversal":
        if payload.emvData is not None:
            raise GatewayError(400,"EMV_DE55_OPERATION")
        if payload.cardId is not None:
            raise GatewayError(400,"GATEWAY_ORIGINAL_CARD_ONLY")
        if req.ReversalRequest.ReversalReason=="Refund":
            return "0200",check_eur(req.ReversalRequest.ReversedAmount),None
        return "0400",None,None
    raise GatewayError(400,"GATEWAY_CATEGORY_UNSUPPORTED")


def status_snapshot(payment_payload,poi_id,tx,reason):
    sale_id,amount,_=payment_fields(payment_payload)
    state=STATES[tx["state"]] if tx else "DECLINED"
    return {"State":state,"DecisionCode":state+"_DEMO" if tx else reason,
            "POITransactionID":poi_id,"SaleTransactionID":sale_id,"Currency":"EUR",
            "RequestedAmount":format(amount,".2f"),"RefundedAmount":tx["refunded"] if tx else "0.00",
            "RemainingRefundableAmount":tx["remainingRefundable"] if tx else "0.00"}


def nexo_response(payload,poi_id,iso,payment_payload):
    h=payload.nexo.SaleToPOIRequest.MessageHeader
    approved=iso["responseCode"]=="00"
    response=result(approved,None if approved else ERRORS[iso["responseCode"]],
                    None if approved else "ISO8583_"+iso["responseCode"]+"_"+iso["reason"])
    tx=iso["transaction"] if h.MessageCategory=="Payment" else iso["originalTransaction"]
    body={"Response":response,"PaymentStatus":status_snapshot(payment_payload,poi_id,tx,iso["reason"])}
    if h.MessageCategory=="Reversal" and approved:
        body.update({"ReversedAmount":money(int(iso["request"]["fields"]["4"])),"Currency":"EUR"})
    return envelope(h,body)


def iso_result(engine,rrn):
    return engine._replays[("card",rrn)][1]


def verify_gateway(conn,engine):
    """Check all persisted correlations against the ISO journal, not a second balance."""
    try:
        rows=conn.execute("""SELECT g.*,i.rrn,i.response_code,i.action
            FROM gateway_operations g JOIN iso8583_operations i ON i.revision=g.revision
            ORDER BY g.revision""").fetchall()
        if len(rows)!=conn.execute("SELECT count(*) FROM gateway_operations").fetchone()[0]:
            fail()
        prior={}
        for row in rows:
            payload=GatewayRequest.model_validate_json(row["request_json"])
            h=payload.nexo.SaleToPOIRequest.MessageHeader
            mti,amount,sale_tx=request_shape(payload)
            if (payload.sessionId!=engine._session or canonical(payload)!=row["request_json"]
                or digest(row["request_json"])!=row["fingerprint"]
                or digest(row["response_json"])!=row["result_digest"]
                or (h.SaleID,h.POIID,h.ServiceID,h.MessageCategory,sale_tx)!=(row["sale_id"],row["poi_id"],row["service_id"],row["category"],row["sale_transaction_id"])):
                fail()
            iso=iso_result(engine,row["rrn"]); f=iso["request"]["fields"]
            if iso["request"]["mti"]!=mti or iso["scenario"]!=payload.scenario or iso["responseCode"]!=row["response_code"] or f.get("55")!=payload.emvData:
                fail()
            if amount is not None and money(int(f["4"]))!=amount:
                fail()
            if row["category"]=="Payment":
                payment_payload=payload
                if row["action"]!="PURCHASE" or f["2"]!=PAN_BY_CARD[payload.cardId] or "90" in f:
                    fail()
            else:
                origin, payment_payload=prior[row["original_revision"]]
                if (origin["category"]!="Payment" or origin["response_code"]!="00" or
                    (origin["sale_id"],origin["poi_id"],origin["poi_transaction_id"])!=(row["sale_id"],row["poi_id"],row["poi_transaction_id"])
                    or payload.nexo.SaleToPOIRequest.ReversalRequest.OriginalPOITransaction.POITransactionID.TransactionID!=row["poi_transaction_id"]
                    or iso["originalRrn"]!=origin["rrn"] or row["action"]!=("REFUND" if mti=="0200" else "REVERSAL")
                    or f.get("90")!=engine._transactions[origin["rrn"]].de90):
                    fail()
            if json.loads(row["response_json"])!=nexo_response(payload,row["poi_transaction_id"],iso,payment_payload):
                fail()
            prior[row["revision"]]=(row,payload)
        return rows
    except StorageError:
        raise
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,GatewayError,ArithmeticError):
        fail()


def record_view(row,engine,replayed=False):
    iso=iso_result(engine,row["rrn"])
    return {"revision":row["revision"],"sessionId":engine._session,"recordedAt":row["created_at"],
            "request":json.loads(row["request_json"]),"nexoResponse":json.loads(row["response_json"]),
            "iso8583":iso,"correlation":{"saleId":row["sale_id"],"poiId":row["poi_id"],
                "serviceId":row["service_id"],"poiTransactionId":row["poi_transaction_id"],
                "rrn":row["rrn"],"originalRrn":iso["originalRrn"],"stan":iso["request"]["fields"]["11"]},
            "replayed":replayed,"simulation":True}


def snapshot(conn,engine,rows=None):
    rows=verify_gateway(conn,engine) if rows is None else rows
    payments=[]
    for r in reversed(rows):
        if r["category"]!="Payment":continue
        p=GatewayRequest.model_validate_json(r["request_json"])
        tx=engine._transactions.get(r["rrn"])
        status=status_snapshot(p,r["poi_transaction_id"],tx.snapshot() if tx else None,iso_result(engine,r["rrn"])["reason"])
        payments.append(status|{"rrn":r["rrn"],"serviceId":r["service_id"],"saleId":r["sale_id"],
                                "poiId":r["poi_id"],"cardId":p.cardId})
    recent=[{"revision":r["revision"],"rrn":r["rrn"],"serviceId":r["service_id"],
             "category":r["category"],"action":r["action"],"responseCode":r["response_code"],
             "poiTransactionId":r["poi_transaction_id"],"recordedAt":r["created_at"]}
            for r in reversed(rows[-30:])]
    return {"sessionId":engine._session,"networkOnline":engine._link,"cards":[c.snapshot() for c in engine._cards.values()],
            "payments":payments,"recentOperations":recent,"operationCount":len(rows),"simulation":True,"persistence":"SQLITE"}


class Gateway:
    def __init__(self,database):
        self.database=database

    def snapshot(self):
        if self.database is None:raise StorageError()
        with self.database.transaction() as conn:
            return snapshot(conn,load_engine(conn))

    def operation(self,session_id,revision):
        if self.database is None:raise StorageError()
        with self.database.transaction() as conn:
            engine=load_engine(conn);engine._require_session(session_id)
            rows=verify_gateway(conn,engine)
            row=next((x for x in rows if x["revision"]==revision),None)
            if row is None:raise GatewayError(404,"GATEWAY_OPERATION_NOT_FOUND")
            return record_view(row,engine)

    def send(self,payload,request_id=None):
        if self.database is None:raise StorageError()
        mti,amount,sale_tx=request_shape(payload)
        req=payload.nexo.SaleToPOIRequest;h=req.MessageHeader
        serialized=canonical(payload);fp=digest(serialized)
        with self.database.transaction(write=True) as conn:
            engine=load_engine(conn);engine._require_session(payload.sessionId)
            rows=verify_gateway(conn,engine)
            key=(h.POIID,h.SaleID,h.ServiceID)
            existing=next((r for r in rows if (r["poi_id"],r["sale_id"],r["service_id"])==key),None)
            if existing is not None:
                if existing["fingerprint"]!=fp:
                    raise GatewayError(409,"SERVICE_ID_CONFLICT")
                self.database.add_audit(conn,PROTOCOL,request_id,"REPLAY_"+existing["response_code"],200)
                return record_view(existing,engine,True)|{"state":snapshot(conn,engine,rows)}
            origin=None
            if h.MessageCategory=="Payment":
                if any((r["poi_id"],r["sale_id"],r["sale_transaction_id"])==(h.POIID,h.SaleID,sale_tx) for r in rows):
                    raise GatewayError(409,"SALE_TRANSACTION_CONFLICT")
                poi_id="POI-"+uuid4().hex;payment_payload=payload
            else:
                poi_id=req.ReversalRequest.OriginalPOITransaction.POITransactionID.TransactionID
                origin=next((r for r in rows if r["category"]=="Payment" and
                             (r["poi_id"],r["sale_id"],r["poi_transaction_id"])==(h.POIID,h.SaleID,poi_id)),None)
                if origin is None:raise GatewayError(404,"GATEWAY_PAYMENT_NOT_FOUND")
                if origin["response_code"]!="00":raise GatewayError(409,"GATEWAY_ORIGINAL_DECLINED")
                payment_payload=GatewayRequest.model_validate_json(origin["request_json"])
            # Prepare and send within the very same SQLite transaction. Reuse
            # the card adapter writer, never call a second committing API.
            meta=session_meta(engine);cards=card_state(engine);txs=engine._transactions.copy()
            history=len(engine._history);keys=set(engine._replays)
            prepared=engine.prepare(payload.sessionId,mti,card_id=payload.cardId,amount=amount,
                original_rrn=origin["rrn"] if origin else None,
                linked_action="refund" if origin and mti=="0200" else None,emv_data=payload.emvData)
            iso=engine.send(payload.sessionId,prepared["request"]["wire"],payload.scenario)
            if iso["replayed"]:fail()
            PersistentISO8583Simulator(self.database)._save(conn,engine,meta,cards,txs,history,keys)
            response=dumps(nexo_response(payload,poi_id,iso,payment_payload))
            conn.execute("INSERT INTO gateway_operations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (engine._revision,h.SaleID,h.POIID,h.ServiceID,h.MessageCategory,sale_tx,poi_id,
                          origin["revision"] if origin else None,fp,serialized,response,digest(response),utc_now()))
            rows=verify_gateway(conn,engine)
            self.database.add_audit(conn,PROTOCOL,request_id,"DECISION_"+iso["responseCode"],200)
            return record_view(rows[-1],engine)|{"state":snapshot(conn,engine,rows)}
