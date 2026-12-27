"""Contrats et cycle de vie du profil Retailer local."""
import copy
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import unittest
from unittest.mock import patch
import httpx
from tests import _db_env
import main
from tempfile import TemporaryDirectory
from pathlib import Path
from app.storage import Database
from app.services.persistent_engines import PersistentRetailerEngine
from app.services.retailer_engine import RetailerEngine
from app.services.retailer_xml import retailer_to_xml
from app.retailer_models import RetailerEnvelope

URL="/api/nexo/retailer"
SALE="DEMO-SALE"
POI="DEMO-POI"
STAMP="2026-05-06T14:30:00Z"

def wrap(cat, service, content, sale=SALE, poi=POI):
    return {"SaleToPOIRequest":{
        "MessageHeader":{"ProtocolVersion":"3.1","MessageClass":"Service",
                         "MessageCategory":cat,"MessageType":"Request",
                         "ServiceID":service,"SaleID":sale,"POIID":poi},
        cat+"Request":content}}

def payment(service="P1", txn="TX-1", amount="25.50", currency="EUR", sale=SALE, poi=POI):
    return wrap("Payment",service,{
        "SaleData":{"SaleTransactionID":{"TransactionID":txn,"TimeStamp":STAMP}},
        "PaymentTransaction":{"AmountsReq":{"Currency":currency,"RequestedAmount":amount}},
        "PaymentData":{"PaymentType":"Normal"}},sale,poi)

def ref_request(cat="TransactionStatus", service="S1", target="P1", sale=SALE, poi=POI):
    content={"MessageReference":{"MessageCategory":"Payment","ServiceID":target,"SaleID":sale,"POIID":poi}}
    if cat=="Abort": content["AbortReason"]="CashierCancel"
    return wrap(cat,service,content,sale,poi)

def reversal(poi_txn, service="R1", reason="Refund", amount="10.00", sale=SALE, poi=POI):
    content={"OriginalPOITransaction":{"POITransactionID":{"TransactionID":poi_txn}},
             "ReversalReason":reason}
    if amount is not None: content["ReversedAmount"]=amount
    return wrap("Reversal",service,content,sale,poi)

def body(res,cat):
    return res.json()["SaleToPOIResponse"][cat+"Response"]

class RetailerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory()
        self.db=Database(Path(self.tmp.name)/"test.db")
        self.engine = PersistentRetailerEngine(self.db)
        self.db_patch=patch.object(main,"database",self.db); self.db_patch.start()
        self.engine_patch=patch.object(main,"retailer_engine",self.engine)
        self.engine_patch.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
    async def asyncTearDown(self):
        await self.client.aclose()
        self.engine_patch.stop(); self.db_patch.stop(); self.tmp.cleanup()
    async def send(self,obj,scenario="approved",http=200):
        res=await self.client.post(URL,params={"scenario":scenario},json=obj)
        self.assertEqual(res.status_code,http,res.text)
        return res
    async def approve(self):
        res=await self.send(payment())
        b=body(res,"Payment")
        self.assertEqual(b["Response"]["Result"],"Success")
        return b["PaymentStatus"]["POITransactionID"]
    async def state(self,service="S1"):
        return body(await self.send(ref_request(service=service)),"TransactionStatus")
    async def test_approved(self):
        res=await self.send(payment())
        hdr=res.json()["SaleToPOIResponse"]["MessageHeader"]
        self.assertEqual(hdr["MessageType"],"Response")
        self.assertEqual(hdr["ServiceID"],"P1")
        self.assertTrue(res.json()["simulation"])
        self.assertEqual(body(res,"Payment")["PaymentStatus"]["State"],"APPROVED")
    async def test_declined_http_success(self):
        res=await self.send(payment(),"declined")
        b=body(res,"Payment")
        self.assertEqual(b["Response"]["Result"],"Failure")
        self.assertEqual(b["PaymentStatus"]["State"],"DECLINED")
        self.assertEqual((await self.state())["PaymentStatus"]["State"],"DECLINED")
    async def test_insufficient_funds(self):
        b=body(await self.send(payment(),"insufficient_funds"),"Payment")
        self.assertEqual(b["Response"]["AdditionalResponse"],"INSUFFICIENT_FUNDS_DEMO")
    async def test_pending_busy(self):
        b=body(await self.send(payment(),"pending"),"Payment")
        self.assertEqual(b["Response"]["ErrorCondition"],"Busy")
        self.assertEqual((await self.state())["Response"]["ErrorCondition"],"Busy")
    async def test_abort_pending(self):
        await self.send(payment(),"pending")
        b=body(await self.send(ref_request("Abort","A1")),"Abort")
        self.assertEqual(b["PaymentStatus"]["State"],"ABORTED")
        self.assertEqual((await self.state())["PaymentStatus"]["State"],"ABORTED")
    async def test_abort_approved_forbidden(self):
        await self.approve()
        b=body(await self.send(ref_request("Abort","A1")),"Abort")
        self.assertEqual(b["Response"]["Result"],"Failure")
        self.assertEqual((await self.state())["PaymentStatus"]["State"],"APPROVED")
    async def test_lost_response_then_status(self):
        res=await self.send(payment(),"timeout_after_approval",504)
        self.assertEqual(res.json()["code"],"SIMULATED_TIMEOUT")
        b=await self.state()
        self.assertEqual(b["PaymentStatus"]["State"],"APPROVED")
        retry=await self.send(payment(),"timeout_after_approval")
        self.assertTrue(retry.json()["replayed"])
        self.assertEqual(body(retry,"Payment")["PaymentStatus"]["POITransactionID"],b["PaymentStatus"]["POITransactionID"])
    async def test_same_service_replay(self):
        first=await self.send(payment())
        second=await self.send(payment(amount=25.5))
        self.assertTrue(second.json()["replayed"])
        self.assertEqual(body(first,"Payment"),body(second,"Payment"))
    async def test_service_id_changed_payload_conflict(self):
        await self.approve()
        res=await self.send(payment(amount="1.00"),http=409)
        self.assertEqual(res.json()["code"],"SERVICE_ID_CONFLICT")
    async def test_different_scenario_conflict(self):
        await self.approve()
        res=await self.send(payment(),"declined",409)
        self.assertEqual(res.json()["code"],"SERVICE_ID_CONFLICT")
    async def test_duplicate_sale_new_service(self):
        await self.approve()
        res=await self.send(payment(service="P2"),http=409)
        self.assertEqual(res.json()["code"],"SALE_TRANSACTION_CONFLICT")
    async def test_service_scope(self):
        await self.approve()
        r=await self.send(payment(poi="DEMO-POI2"))
        self.assertFalse(r.json()["replayed"])
    async def test_status_not_found(self):
        self.assertEqual((await self.state())["Response"]["ErrorCondition"],"NotFound")
    async def test_status_cross_scope_not_found(self):
        await self.approve()
        b=body(await self.send(ref_request(poi="DEMO-POI2")),"TransactionStatus")
        self.assertEqual(b["Response"]["ErrorCondition"],"NotFound")
    async def test_reference_scope_mismatch(self):
        obj=ref_request()
        obj["SaleToPOIRequest"]["TransactionStatusRequest"]["MessageReference"]["SaleID"]="DEMO-OTHER"
        await self.send(obj,http=400)
    async def test_total_cancellation(self):
        poi=await self.approve()
        b=body(await self.send(reversal(poi,reason="MerchantCancel",amount=None)),"Reversal")
        self.assertEqual(b["PaymentStatus"]["State"],"REVERSED")
        self.assertEqual(b["ReversedAmount"],"25.50")
        self.assertEqual((await self.state())["PaymentStatus"]["RemainingRefundableAmount"],"0.00")
    async def test_double_cancellation_not_allowed(self):
        poi=await self.approve()
        await self.send(reversal(poi,reason="MerchantCancel",amount=None))
        b=body(await self.send(reversal(poi,service="R2",reason="MerchantCancel",amount=None)),"Reversal")
        self.assertEqual(b["Response"]["Result"],"Failure")
    async def test_partial_refund_and_full_refund(self):
        poi=await self.approve()
        b=body(await self.send(reversal(poi)),"Reversal")["PaymentStatus"]
        self.assertEqual((b["State"],b["RemainingRefundableAmount"]),("PARTIALLY_REFUNDED","15.50"))
        b=body(await self.send(reversal(poi,service="R2",amount="15.50")),"Reversal")["PaymentStatus"]
        self.assertEqual((b["State"],b["RefundedAmount"]),("REFUNDED","25.50"))
    async def test_overrefund_not_mutated(self):
        poi=await self.approve()
        await self.send(reversal(poi))
        b=body(await self.send(reversal(poi,service="R2",amount="15.51")),"Reversal")
        self.assertEqual(b["Response"]["AdditionalResponse"],"REFUND_EXCEEDS_BALANCE")
        self.assertEqual((await self.state())["PaymentStatus"]["RefundedAmount"],"10.00")
    async def test_refund_replay_no_double_debit(self):
        p=await self.approve()
        first=await self.send(reversal(p))
        again=await self.send(reversal(p))
        self.assertTrue(again.json()["replayed"])
        self.assertEqual(body(first,"Reversal"),body(again,"Reversal"))
        self.assertEqual((await self.state())["PaymentStatus"]["RefundedAmount"],"10.00")
    async def test_cancel_after_partial_refund_rejected(self):
        poi=await self.approve()
        await self.send(reversal(poi))
        b=body(await self.send(reversal(poi,service="R2",reason="MerchantCancel",amount=None)),"Reversal")
        self.assertEqual(b["Response"]["AdditionalResponse"],"CANNOT_CANCEL")
    async def test_refund_after_cancel_rejected(self):
        poi=await self.approve()
        await self.send(reversal(poi,reason="MerchantCancel",amount=None))
        b=body(await self.send(reversal(poi,service="R2")),"Reversal")
        self.assertEqual(b["Response"]["AdditionalResponse"],"NOT_REFUNDABLE")
    async def test_refund_declined_rejected(self):
        p=body(await self.send(payment(),"declined"),"Payment")["PaymentStatus"]["POITransactionID"]
        b=body(await self.send(reversal(p)),"Reversal")
        self.assertEqual(b["Response"]["Result"],"Failure")
    async def test_refund_cross_scope_rejected(self):
        p=await self.approve()
        b=body(await self.send(reversal(p,poi="DEMO-POI2")),"Reversal")
        self.assertEqual(b["Response"]["ErrorCondition"],"NotFound")
    async def test_invalid_refund_amount(self):
        p=await self.approve()
        r=await self.send(reversal(p,amount="-1"),http=400)
        self.assertEqual(r.json()["code"],"NON_POSITIVE_AMOUNT")
        self.assertEqual((await self.state())["PaymentStatus"]["RefundedAmount"],"0.00")
    async def test_refund_precision(self):
        p=await self.approve()
        r=await self.send(reversal(p,amount="0.001"),http=400)
        self.assertEqual(r.json()["code"],"INVALID_AMOUNT_PRECISION")
    async def test_payment_amount_zero(self):
        r=await self.send(payment(amount=0),http=400)
        self.assertEqual(r.json()["code"],"NON_POSITIVE_AMOUNT")
    async def test_payment_currency_not_supported(self):
        r=await self.send(payment(currency="ZZZ"),http=400)
        self.assertEqual(r.json()["code"],"UNSUPPORTED_CURRENCY")
    async def test_payment_precision(self):
        r=await self.send(payment(amount="2.001"),http=400)
        self.assertEqual(r.json()["code"],"INVALID_AMOUNT_PRECISION")
    async def test_payment_jpy_zero_decimals(self):
        b=body(await self.send(payment(currency="JPY",amount="500")),"Payment")
        self.assertEqual(b["PaymentStatus"]["RequestedAmount"],"500")
    async def test_header_body_mismatch(self):
        obj=payment(); obj["SaleToPOIRequest"]["MessageHeader"]["MessageCategory"]="Abort"
        await self.send(obj,http=400)
    async def test_unknown_scenario(self):
        res=await self.send(payment(),"not-valid",400)
        self.assertEqual(res.json()["code"],"INVALID_SCENARIO")
    async def test_scenario_disallowed_for_status(self):
        res=await self.send(ref_request(),"pending",400)
        self.assertEqual(res.json()["code"],"INVALID_SCENARIO")
    async def test_no_card_fields_accepted_or_echoed(self):
        obj=payment(); marker="SYNTHETIC_SECRET_MARKER"
        obj["SaleToPOIRequest"]["PaymentRequest"]["PaymentData"][marker]="secret"
        res=await self.send(obj,http=400)
        self.assertNotIn(marker,res.text); self.assertNotIn("secret",res.text)
    async def test_invalid_service_id(self):
        await self.send(payment(service="12345678901"),http=400)
    async def test_non_demo_poi_rejected(self):
        await self.send(payment(poi="STORE-123"),http=400)
    async def test_unaware_timestamp_rejected(self):
        obj=payment()
        obj["SaleToPOIRequest"]["PaymentRequest"]["SaleData"]["SaleTransactionID"]["TimeStamp"]="2026-05-06T14:30:00"
        await self.send(obj,http=400)
    async def test_missing_schema_fail_closed(self):
        with patch.object(main,"retailer_validator",None):
            r=await self.send(payment(),http=503)
            self.assertEqual(r.json()["code"],"SCHEMA_UNAVAILABLE")
            self.assertEqual((await self.client.get("/health")).status_code,503)
        self.assertEqual(self.db.overview()["counts"]["nexo_requests"],0)
    async def test_xsd_is_called(self):
        class Rejecting:
            def validate_xml(self,xml):
                return False,"XSD_VALIDATION_FAILED"
        with patch.object(main,"retailer_validator",Rejecting()):
            await self.send(payment(),http=400)
        self.assertEqual(self.db.overview()["counts"]["nexo_requests"],0)
    async def test_capacity_existing_retry_still_possible(self):
        self.engine.max_requests=1
        await self.approve()
        r=await self.send(ref_request(),http=503)
        self.assertEqual(r.json()["code"],"DEMO_CAPACITY_REACHED")
        self.assertTrue((await self.send(payment())).json()["replayed"])
    async def test_openapi_and_assets(self):
        r=await self.client.get("/openapi.json")
        op=r.json()["paths"][URL]["post"]
        self.assertIn("requestBody",op); self.assertIn("504",op["responses"])
        self.assertEqual((await self.client.get("/static/retailer.js")).status_code,200)
        self.assertIn("retailer-content",(await self.client.get("/")).text)

class RetailerServiceTests(unittest.TestCase):
    def test_xml_attributes(self):
        model=RetailerEnvelope.model_validate(payment())
        xml=retailer_to_xml(model)
        self.assertIn('ProtocolVersion="3.1"',xml)
        self.assertIn('RequestedAmount="25.50"',xml)
        self.assertTrue(main.retailer_validator.validate_xml(xml)[0])
    def test_concurrent_refunds_atomic(self):
        engine=RetailerEngine()
        r=engine.handle(RetailerEnvelope.model_validate(payment()))
        poi=r.body["SaleToPOIResponse"]["PaymentResponse"]["PaymentStatus"]["POITransactionID"]
        def worker(n):
            req=RetailerEnvelope.model_validate(reversal(poi,service="R"+str(n),amount="20.00"))
            return engine.handle(req).body["SaleToPOIResponse"]["ReversalResponse"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(worker,[1,2]))
        self.assertEqual(sum(r["Response"]["Result"]=="Success" for r in responses),1)
        p=engine._by_poi_txn[poi]
        self.assertEqual(p.refunded,Decimal("20.00"))
    def test_concurrent_same_service_replayed(self):
        engine=RetailerEngine()
        request=RetailerEnvelope.model_validate(payment())
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _:engine.handle(request),range(8)))
        self.assertEqual(sum(not x.replayed for x in results),1)
        self.assertEqual(len(engine._by_poi_txn),1)
