"""Moteur Retailer de démonstration, atomique et en mémoire (un seul processus)."""
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
from threading import RLock
from uuid import uuid4

from app.retailer_models import RetailerEnvelope, RetailerHeader
from app.services.business_validator import CURRENCY_SCALE, check_amount

SCENARIOS = frozenset({"approved", "declined", "insufficient_funds", "pending", "timeout_after_approval"})
ZERO = Decimal(0)

class EngineError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(code)

@dataclass
class Payment:
    sale_id: str
    poi_id: str
    service_id: str
    transaction_id: str
    poi_transaction_id: str
    amount: Decimal
    currency: str
    state: str
    error: str | None = None
    refunded: Decimal = ZERO
    reason: str | None = None

    def money(self, amount):
        return f"{amount:.{CURRENCY_SCALE[self.currency]}f}"

    def snapshot(self):
        remaining = self.amount-self.refunded if self.state in {"APPROVED","PARTIALLY_REFUNDED"} else ZERO
        return {"State": self.state, "DecisionCode": self.reason or self.state+"_DEMO",
                "POITransactionID": self.poi_transaction_id,
                "SaleTransactionID": self.transaction_id, "Currency": self.currency,
                "RequestedAmount": self.money(self.amount),
                "RefundedAmount": self.money(self.refunded),
                "RemainingRefundableAmount": self.money(remaining)}

@dataclass(frozen=True)
class Outcome:
    body: dict
    replayed: bool = False
    timeout: bool = False

def fingerprint(payload, scenario):
    def canonical(v):
        if isinstance(v, Decimal):
            return format(v.normalize(),"f")
        if isinstance(v, dict):
            return {k: canonical(x) for k,x in v.items()}
        return v
    raw = json.dumps([canonical(payload.model_dump(exclude_none=True)),scenario],
                     sort_keys=True, separators=(",",":"))
    return sha256(raw.encode()).hexdigest()

def response_header(header: RetailerHeader):
    return header.model_dump() | {"MessageType":"Response"}

def result(success, error=None, detail=None):
    value = {"Result":"Success" if success else "Failure"}
    if error:
        value["ErrorCondition"] = error
    if detail:
        value["AdditionalResponse"] = detail
    return value

def envelope(header, response):
    return {"SaleToPOIResponse":{"MessageHeader":response_header(header),
                                header.MessageCategory+"Response":response}}

class RetailerEngine:
    def __init__(self, max_requests=2000):
        self.max_requests=max_requests
        self._lock=RLock()
        self._requests={}  # scope + service ID -> (fingerprint, response snapshot)
        self._by_service={}
        self._by_sale_txn={}
        self._by_poi_txn={}

    @staticmethod
    def _key(header):
        return header.POIID, header.SaleID, header.ServiceID

    def handle(self, payload: RetailerEnvelope, scenario="approved", request_id=None) -> Outcome:
        req=payload.SaleToPOIRequest
        header=req.MessageHeader
        if scenario not in SCENARIOS or (header.MessageCategory != "Payment" and scenario != "approved"):
            raise EngineError(400,"INVALID_SCENARIO")
        key=self._key(header)
        digest=fingerprint(payload,scenario)
        with self._lock:
            if key in self._requests:
                old,response=self._requests[key]
                if old != digest:
                    raise EngineError(409,"SERVICE_ID_CONFLICT")
                return Outcome(deepcopy(response),replayed=True)
            if len(self._requests) >= self.max_requests:
                raise EngineError(503,"DEMO_CAPACITY_REACHED")
            if header.MessageCategory == "Payment":
                response=self._payment(req,scenario)
            elif header.MessageCategory == "TransactionStatus":
                response=self._status(req)
            elif header.MessageCategory == "Abort":
                response=self._abort(req)
            else:
                response=self._reversal(req)
            self._requests[key]=(digest,deepcopy(response))
            return Outcome(deepcopy(response),timeout=(scenario=="timeout_after_approval"))

    def _payment(self, req, scenario):
        h=req.MessageHeader
        body=req.PaymentRequest
        amt=body.PaymentTransaction.AmountsReq
        txn=body.SaleData.SaleTransactionID.TransactionID
        check_amount(amt.RequestedAmount,amt.Currency)
        sale_key=(h.POIID,h.SaleID,txn)
        if sale_key in self._by_sale_txn:
            raise EngineError(409,"SALE_TRANSACTION_CONFLICT")
        if scenario in {"approved","timeout_after_approval"}:
            state,error="APPROVED",None
        elif scenario=="pending":
            state,error="PENDING","Busy"
        elif scenario=="insufficient_funds":
            state,error="DECLINED","Refusal"
        else:
            state,error="DECLINED","Refusal"
        p=Payment(h.SaleID,h.POIID,h.ServiceID,txn,"POI-"+uuid4().hex,
                  amt.RequestedAmount,amt.Currency,state,error)
        p.reason = ("INSUFFICIENT_FUNDS_DEMO" if scenario=="insufficient_funds" else
                    "DECLINED_DEMO" if scenario=="declined" else
                    "IN_PROGRESS_DEMO" if scenario=="pending" else "APPROVED_DEMO")
        self._by_service[self._key(h)]=p
        self._by_sale_txn[sale_key]=p
        self._by_poi_txn[p.poi_transaction_id]=p
        res=result(state=="APPROVED",error,
                   "INSUFFICIENT_FUNDS_DEMO" if scenario=="insufficient_funds"
                   else "DECLINED_DEMO" if scenario=="declined"
                   else "IN_PROGRESS_DEMO" if scenario=="pending" else None)
        return envelope(h,{"Response":res,"PaymentStatus":p.snapshot()})

    def _reference(self,ref):
        return self._by_service.get((ref.POIID,ref.SaleID,ref.ServiceID))

    def _status(self,req):
        h=req.MessageHeader
        ref=req.TransactionStatusRequest.MessageReference
        p=self._reference(ref)
        if p is None:
            return envelope(h,{"Response":result(False,"NotFound","PAYMENT_NOT_FOUND")})
        # Success for a successfully retrieved completed transaction, regardless of original decision.
        return envelope(h,{"Response":result(p.state!="PENDING",
                                             "Busy" if p.state=="PENDING" else None),
                           "PaymentStatus":p.snapshot()})

    def _abort(self,req):
        h=req.MessageHeader
        p=self._reference(req.AbortRequest.MessageReference)
        if p is None:
            return envelope(h,{"Response":result(False,"NotFound","PAYMENT_NOT_FOUND")})
        if p.state!="PENDING":
            return envelope(h,{"Response":result(False,"NotAllowed","NOT_PENDING"),
                               "PaymentStatus":p.snapshot()})
        p.state,p.error,p.reason="ABORTED","Aborted","ABORTED_DEMO"
        return envelope(h,{"Response":result(True),"PaymentStatus":p.snapshot()})

    def _reversal(self,req):
        h=req.MessageHeader
        body=req.ReversalRequest
        p=self._by_poi_txn.get(body.OriginalPOITransaction.POITransactionID.TransactionID)
        if p is None or (p.sale_id,p.poi_id)!=(h.SaleID,h.POIID):
            return envelope(h,{"Response":result(False,"NotFound","PAYMENT_NOT_FOUND")})
        if body.ReversalReason=="MerchantCancel":
            if p.state!="APPROVED" or p.refunded!=ZERO:
                return envelope(h,{"Response":result(False,"NotAllowed","CANNOT_CANCEL"),
                                   "PaymentStatus":p.snapshot()})
            p.state,p.reason="REVERSED","REVERSED_DEMO"
            return envelope(h,{"Response":result(True),"ReversedAmount":p.money(p.amount),
                               "Currency":p.currency,"PaymentStatus":p.snapshot()})
        if p.state not in {"APPROVED","PARTIALLY_REFUNDED"}:
            return envelope(h,{"Response":result(False,"NotAllowed","NOT_REFUNDABLE"),
                               "PaymentStatus":p.snapshot()})
        amount=body.ReversedAmount
        check_amount(amount,p.currency)
        if amount>p.amount-p.refunded:
            return envelope(h,{"Response":result(False,"NotAllowed","REFUND_EXCEEDS_BALANCE"),
                               "PaymentStatus":p.snapshot()})
        p.refunded+=amount
        p.state="REFUNDED" if p.refunded==p.amount else "PARTIALLY_REFUNDED"
        p.reason=p.state+"_DEMO"
        return envelope(h,{"Response":result(True),"ReversedAmount":p.money(amount),
                           "Currency":p.currency,"PaymentStatus":p.snapshot()})
