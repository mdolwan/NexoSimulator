"""Scénarios HTTP prédéfinis ; exécutés uniquement par le processus de campagne."""
from copy import deepcopy
from decimal import Decimal
from unittest.mock import patch

from app.services.iso_flow_engine import ACCOUNTS

NEXO = "/api/nexo/retailer"
ISO = "/api/iso20022/flow"
A, B = ACCOUNTS["DEMO-A"], ACCOUNTS["DEMO-B"]

def wrap(category, service, content, sale="DEMO-SALE", poi="DEMO-POI"):
    return {"SaleToPOIRequest": {
        "MessageHeader": {"ProtocolVersion":"3.1","MessageClass":"Service",
            "MessageCategory":category,"MessageType":"Request","ServiceID":service,
            "SaleID":sale,"POIID":poi},
        category+"Request":content}}

def payment(service="P1", txn="TX-1", amount="100.00", currency="EUR"):
    return wrap("Payment",service,{
        "SaleData":{"SaleTransactionID":{"TransactionID":txn,"TimeStamp":"2026-01-01T10:00:00Z"}},
        "PaymentTransaction":{"AmountsReq":{"Currency":currency,"RequestedAmount":amount}},
        "PaymentData":{"PaymentType":"Normal"}})

def ref_request(category="TransactionStatus", service="S1"):
    data={"MessageReference":{"MessageCategory":"Payment","ServiceID":"P1","SaleID":"DEMO-SALE","POIID":"DEMO-POI"}}
    if category=="Abort": data["AbortReason"]="CashierCancel"
    return wrap(category,service,data)

def reversal(poi_txn, service="R1", amount="25.00", reason="Refund", poi="DEMO-POI"):
    data={"OriginalPOITransaction":{"POITransactionID":{"TransactionID":poi_txn}},"ReversalReason":reason}
    if amount is not None: data["ReversedAmount"]=amount
    return wrap("Reversal",service,data,poi=poi)

def batch(amounts=("100.00",),suffix="1"):
    total=str(sum((Decimal(str(x)) for x in amounts),Decimal(0)))
    def account(iban): return {"Id":{"IBAN":iban}}
    txs=[{"PmtId":{"InstrId":f"DEMO-I-{suffix}-{i}","EndToEndId":f"DEMO-E-{suffix}-{i}"},
          "Amt":{"InstdAmt":{"@Ccy":"EUR","#text":amt}},"Cdtr":{"Nm":"DEMO CLIENT B"},
          "CdtrAcct":account(B)} for i,amt in enumerate(amounts)]
    return {"CstmrCdtTrfInitn":{"GrpHdr":{"MsgId":"DEMO-MSG-"+suffix,
        "CreDtTm":"2026-01-01T10:00:00Z","NbOfTxs":len(txs),"CtrlSum":total,
        "InitgPty":{"Nm":"DEMO CLIENT A"}},"PmtInf":{
        "PmtInfId":"DEMO-PMT-"+suffix,"PmtMtd":"TRF","NbOfTxs":len(txs),"CtrlSum":total,
        "Dbtr":{"Nm":"DEMO CLIENT A"},"DbtrAcct":account(A),"CdtTrfTxInf":txs}}}

async def nexo_approved(c):
    data=await c.pay()
    c.eq("Résultat métier","Success",data["Response"]["Result"])
    c.eq("État","APPROVED",data["PaymentStatus"]["State"])
    status=await c.status()
    c.eq("Montant initial","100.00",status["PaymentStatus"]["RequestedAmount"])
    c.eq("État consulté","APPROVED",status["PaymentStatus"]["State"])
    await c.count("nexo_payments",1)

async def nexo_declined(c):
    data=await c.pay(scenario="declined")
    c.eq("Résultat métier","Failure",data["Response"]["Result"])
    c.eq("Condition d'erreur","Refusal",data["Response"]["ErrorCondition"])
    c.eq("État","DECLINED",data["PaymentStatus"]["State"])
    c.eq("Solde remboursable","0.00",data["PaymentStatus"]["RemainingRefundableAmount"])
    await c.count("nexo_payments",1)

async def nexo_insufficient(c):
    data=await c.pay(scenario="insufficient_funds")
    c.eq("Résultat métier","Failure",data["Response"]["Result"])
    c.eq("Motif","INSUFFICIENT_FUNDS_DEMO",data["Response"]["AdditionalResponse"])
    c.eq("Solde remboursable","0.00",data["PaymentStatus"]["RemainingRefundableAmount"])

async def nexo_abort(c):
    data=await c.pay(scenario="pending")
    c.eq("État initial","PENDING",data["PaymentStatus"]["State"])
    data=await c.retailer(ref_request("Abort","A1"))
    c.eq("État après Abort","ABORTED",data["PaymentStatus"]["State"])
    c.eq("Résultat Abort","Success",data["Response"]["Result"])
    c.eq("État consulté","ABORTED",(await c.status())["PaymentStatus"]["State"])

async def nexo_refund(c):
    pid=await c.approve()
    first=await c.retailer(reversal(pid))
    c.eq("État partiel","PARTIALLY_REFUNDED",first["PaymentStatus"]["State"])
    c.eq("Remboursé","25.00",first["PaymentStatus"]["RefundedAmount"])
    c.eq("Reste","75.00",first["PaymentStatus"]["RemainingRefundableAmount"])
    second=await c.retailer(reversal(pid,"R2","75.00"))
    c.eq("État final","REFUNDED",second["PaymentStatus"]["State"])
    c.eq("Total remboursé","100.00",second["PaymentStatus"]["RefundedAmount"])
    c.eq("Reste final","0.00",second["PaymentStatus"]["RemainingRefundableAmount"])

async def nexo_overrefund(c):
    pid=await c.approve()
    await c.retailer(reversal(pid))
    data=await c.retailer(reversal(pid,"R2","100.00"))
    c.eq("Résultat métier","Failure",data["Response"]["Result"])
    c.eq("Motif","REFUND_EXCEEDS_BALANCE",data["Response"]["AdditionalResponse"])
    current=(await c.status())["PaymentStatus"]
    c.eq("Montant remboursé inchangé","25.00",current["RefundedAmount"])
    c.eq("Solde remboursable inchangé","75.00",current["RemainingRefundableAmount"])

async def nexo_cancel(c):
    pid=await c.approve()
    data=await c.retailer(reversal(pid,reason="MerchantCancel",amount=None))
    c.eq("Résultat","Success",data["Response"]["Result"])
    c.eq("État après annulation","REVERSED",data["PaymentStatus"]["State"])
    data=await c.retailer(reversal(pid,"R2","25.00"))
    c.eq("Remboursement ultérieur refusé","NOT_REFUNDABLE",data["Response"]["AdditionalResponse"])

async def nexo_timeout(c):
    p=payment()
    data=await c.send("POST",NEXO,params={"scenario":"timeout_after_approval"},json=p,http=504)
    c.eq("Code timeout","SIMULATED_TIMEOUT",data["code"])
    check=await c.status()
    c.eq("État malgré la perte de réponse","APPROVED",check["PaymentStatus"]["State"])
    replay=await c.send("POST",NEXO,params={"scenario":"timeout_after_approval"},json=p)
    c.eq("Rejeu reconnu",True,replay["replayed"])
    c.eq("Même identifiant POI",True,
         replay["SaleToPOIResponse"]["PaymentResponse"]["PaymentStatus"]["POITransactionID"]==check["PaymentStatus"]["POITransactionID"])
    await c.count("nexo_payments",1)

async def nexo_refund_replay(c):
    pid=await c.approve()
    req=reversal(pid)
    await c.retailer(req)
    data=await c.send("POST",NEXO,json=req)
    c.eq("Rejeu reconnu",True,data["replayed"])
    c.eq("Remboursement unique","25.00",(await c.status())["PaymentStatus"]["RefundedAmount"])
    await c.count("nexo_requests",3)

async def nexo_service_conflict(c):
    await c.approve()
    data=await c.send("POST",NEXO,json=payment(amount="200.00"),http=409)
    c.eq("Motif","SERVICE_ID_CONFLICT",data["code"])
    c.eq("Montant initial conservé","100.00",(await c.status())["PaymentStatus"]["RequestedAmount"])
    await c.count("nexo_payments",1)

async def nexo_sale_conflict(c):
    await c.approve()
    data=await c.send("POST",NEXO,json=payment(service="P2"),http=409)
    c.eq("Motif","SALE_TRANSACTION_CONFLICT",data["code"])
    await c.count("nexo_payments",1)

async def nexo_amount_invalid(c):
    for amount,code in (("-1","NON_POSITIVE_AMOUNT"),("2.001","INVALID_AMOUNT_PRECISION")):
        data=await c.send("POST",NEXO,json=payment(amount=amount),http=400)
        c.eq("Motif pour "+amount,code,data["code"])
    await c.count("nexo_payments",0)
    await c.count("nexo_requests",0)

async def nexo_scope(c):
    pid=await c.approve()
    data=await c.retailer(reversal(pid,poi="DEMO-POI2"))
    c.eq("Résultat hors périmètre","Failure",data["Response"]["Result"])
    c.eq("Condition","NotFound",data["Response"]["ErrorCondition"])
    c.eq("Montant remboursé inchangé","0.00",(await c.status())["PaymentStatus"]["RefundedAmount"])

async def iso_settle(c):
    init=await c.submit()
    c.eq("État initial","ACCEPTED",init["stage"])
    await c.balances("1000.00","500.00",0)
    d=await c.advance(init["flowId"],"dispatch")
    c.eq("État dispatch","DISPATCHED",d["stage"])
    await c.balances("1000.00","500.00",0)
    r=await c.advance(init["flowId"],"settle")
    c.eq("État final","SETTLED",r["stage"])
    c.eq("Montant réglé","100.00",r["summary"]["settledAmount"])
    c.eq("Notification camt.054",True,any(m["type"]=="camt.054" for m in r["messages"]))
    a,b=await c.statement("DEMO-A"),await c.statement("DEMO-B")
    c.eq("Débits compte A","100.00",a["totalDebits"])
    c.eq("Crédits compte B","100.00",b["totalCredits"])
    c.eq("Type du relevé","camt.053",a["message"]["type"])
    c.eq("Documents valides et privés",True,all(
        c.main.iso_flow_validators[m["type"]].validate_xml(m["xml"])[0] and m["profile"]=="DEMO_PRIVATE"
        for m in r["messages"]+[a["message"],b["message"]]))
    await c.balances("900.00","600.00",2)

async def iso_reject_bank(c):
    r=await c.submit(scenario="reject_at_bank")
    c.eq("État","REJECTED",r["stage"])
    c.eq("Montant rejeté","100.00",r["summary"]["rejectedAmount"])
    c.eq("Messages générés",["pain.001","pain.002"],[m["type"] for m in r["messages"]])
    await c.balances("1000.00","500.00",0)

async def iso_reject_interbank(c):
    fid=await c.dispatched()
    r=await c.advance(fid,"reject")
    c.eq("État","REJECTED",r["stage"])
    c.eq("Montant rejeté","100.00",r["summary"]["rejectedAmount"])
    c.eq("Absence de camt.054",False,any(m["type"]=="camt.054" for m in r["messages"]))
    await c.balances("1000.00","500.00",0)

async def iso_partial(c):
    fid=await c.dispatched(("100.00","50.00"))
    r=await c.advance(fid,"partial")
    c.eq("État","PARTIAL",r["stage"])
    c.eq("Montant réglé","100.00",r["summary"]["settledAmount"])
    c.eq("Montant rejeté","50.00",r["summary"]["rejectedAmount"])
    c.eq("Statuts des virements",["ACSC","RJCT"],[t["status"] for t in r["transfers"]])
    await c.balances("900.00","600.00",2)

async def iso_funds(c):
    fid=await c.dispatched(("1200.00",))
    r=await c.advance(fid,"settle")
    c.eq("État","REJECTED",r["stage"])
    c.eq("Motif","AM04",r["transfers"][0]["reason"])
    await c.balances("1000.00","500.00",0)

async def iso_transition(c):
    r=await c.submit()
    data=await c.advance(r["flowId"],"settle",http=409)
    c.eq("Motif","ISO_INVALID_TRANSITION",data["code"])
    current=await c.send("GET",ISO+"/"+r["flowId"])
    c.eq("État conservé","ACCEPTED",current["stage"])
    await c.balances("1000.00","500.00",0)

async def iso_replay(c):
    r=await c.submit()
    again=await c.submit()
    c.eq("Rejeu du lot",True,again["replayed"])
    c.eq("Même cycle",True,again["flowId"]==r["flowId"])
    await c.advance(r["flowId"],"dispatch")
    await c.advance(r["flowId"],"settle")
    r2=await c.advance(r["flowId"],"settle")
    c.eq("Rejeu du règlement",True,r2["replayed"])
    await c.count("iso_flows",1)
    await c.balances("900.00","600.00",2)

async def iso_msg_conflict(c):
    await c.submit()
    r=await c.submit(batch(("101.00",)),http=409)
    c.eq("Motif","ISO_MESSAGE_ID_CONFLICT",r["code"])
    await c.count("iso_flows",1)
    await c.balances("1000.00","500.00",0)

async def iso_duplicate_e2e(c):
    b=batch()
    await c.submit(b)
    b2=deepcopy(b)
    b2["CstmrCdtTrfInitn"]["GrpHdr"]["MsgId"]="DEMO-NEW"
    r=await c.submit(b2,http=409)
    c.eq("Motif","ISO_END_TO_END_CONFLICT",r["code"])
    await c.count("iso_flows",1)
    await c.count("iso_transfers",1)

async def iso_sum(c):
    b=batch()
    b["CstmrCdtTrfInitn"]["GrpHdr"]["CtrlSum"]="50.00"
    r=await c.submit(b,http=400)
    c.eq("Motif","CONTROL_SUM_MISMATCH",r["code"])
    await c.count("iso_flows",0)
    await c.balances("1000.00","500.00",0)

async def iso_rollback(c):
    fid=await c.dispatched()
    class RejectingValidator:
        def validate_xml(self,xml):
            return False,"XSD_VALIDATION_FAILED"
    # Injection contrôlée dans le processus isolé, jamais dans le serveur principal.
    with patch.dict(c.main.iso_flow_validators,{"camt.054":RejectingValidator()}):
        r=await c.advance(fid,"settle",http=500)
        c.eq("Motif","ISO_DOCUMENT_VALIDATION_FAILED",r["code"])
    current=await c.send("GET",ISO+"/"+fid)
    c.eq("État conservé après rollback","DISPATCHED",current["stage"])
    await c.balances("1000.00","500.00",0)
    r=await c.advance(fid,"settle")
    c.eq("Reprise réussie","SETTLED",r["stage"])
    await c.balances("900.00","600.00",2)

async def db_reopen(c):
    pid=await c.approve()
    await c.retailer(reversal(pid))
    fid=await c.dispatched()
    await c.advance(fid,"settle")
    c.reopen()
    current=await c.status()
    c.eq("Remboursement conservé","25.00",current["PaymentStatus"]["RefundedAmount"])
    c.eq("Référence POI conservée",True,current["PaymentStatus"]["POITransactionID"]==pid)
    current=await c.send("GET",ISO+"/"+fid)
    c.eq("Cycle conservé","SETTLED",current["stage"])
    await c.balances("900.00","600.00",2)

async def api_json(c):
    data=await c.send("POST",NEXO,http=400,content='{"x":1,"x":2}',headers={"content-type":"application/json"})
    c.eq("Motif JSON ambigu","INVALID_JSON",data["code"])
    p=payment()
    p["SaleToPOIRequest"]["PaymentRequest"]["PaymentData"]["INCONNU_DEMO"]="VALEUR_DEMO"
    data=await c.send("POST",NEXO,http=400,json=p)
    c.eq("Motif champ interdit","INVALID_REQUEST",data["code"])
    c.eq("Aucune donnée brute renvoyée",False,"VALEUR_DEMO" in str(data) or "INCONNU_DEMO" in str(data))
    await c.count("nexo_payments",0)
    await c.count("nexo_requests",0)

async def api_missing_xsd(c):
    with patch.object(c.main,"retailer_validator",None):
        data=await c.send("POST",NEXO,http=503,json=payment())
        c.eq("Motif","SCHEMA_UNAVAILABLE",data["code"])
    await c.count("nexo_payments",0)
    await c.count("nexo_requests",0)

HANDLERS = {
    "NEX-01":nexo_approved,"NEX-02":nexo_declined,"NEX-03":nexo_insufficient,
    "NEX-04":nexo_abort,"NEX-05":nexo_refund,"NEX-06":nexo_overrefund,"NEX-07":nexo_cancel,
    "NEX-08":nexo_timeout,"NEX-09":nexo_refund_replay,"NEX-10":nexo_service_conflict,
    "NEX-11":nexo_sale_conflict,"NEX-12":nexo_amount_invalid,"NEX-13":nexo_scope,
    "ISO-01":iso_settle,"ISO-02":iso_reject_bank,"ISO-03":iso_reject_interbank,
    "ISO-04":iso_partial,"ISO-05":iso_funds,"ISO-06":iso_transition,"ISO-07":iso_replay,
    "ISO-08":iso_msg_conflict,"ISO-09":iso_duplicate_e2e,"ISO-10":iso_sum,"ISO-11":iso_rollback,
    "DB-01":db_reopen,"API-01":api_json,"API-02":api_missing_xsd,
}

# Expanded release campaign; all cases use the same isolated HTTP harness.
from app.scenario_card_cases import HANDLERS as CARD_HANDLERS
HANDLERS.update(CARD_HANDLERS)
