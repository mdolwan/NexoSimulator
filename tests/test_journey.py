"""End-to-end actual virtual-card services, gateway ledger, durable exact replay."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import unittest

import httpx
from tests import _db_env
import main
from app.journey_models import JourneyPrepare
from app.gateway_models import GatewayRequest
from app.services import journey as j, emv_tlv as emv, smartcard as sc, contactless as cl
from app.services.gateway import Gateway, canonical
from app.services.iso8583_simulator import SimulatorError
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.storage import Database, SCHEMA_VERSION
from tests.test_retailer import payment, reversal

JID="1234567890ABCDEF12345678"
STAMP="2026-12-30T12:00:00Z"


class PreviewTests(unittest.TestCase):
    def preview(self,mode="contact",amount="100.00"):
        return j.preview(str(uuid4()),JID,mode,"DEMO-ACTIVE",amount,"normal",STAMP)
    def test_contact_calls_real_card_machine(self):
        calls=[]
        original=sc.VirtualCard.exchange
        def wrapped(obj,rev,value):
            calls.append(value);return original(obj,rev,value)
        with patch.object(sc.VirtualCard,"exchange",wrapped):
            d,p=self.preview()
        self.assertEqual(len(calls),4);self.assertEqual(d["status"],"READY")
        self.assertEqual(d["steps"][1]["response"]["hex"],sc.ATR)
        self.assertEqual([x["result"] for x in d["steps"] if x["protocol"]=="APDU"],["9000"]*4)
        self.assertEqual(d["emv"],emv.example());self.assertEqual(p.emvData,emv.example()["hex"])
    def test_contactless_calls_real_rf_and_apdu(self):
        rf=[];apdu=[];orig_rf=cl.VirtualField.rf_exchange;orig_apdu=cl.VirtualField.apdu_exchange
        def r(obj,rev,h,n):rf.append((h,n));return orig_rf(obj,rev,h,n)
        def a(obj,rev,h):apdu.append(h);return orig_apdu(obj,rev,h)
        with patch.object(cl.VirtualField,"rf_exchange",r),patch.object(cl.VirtualField,"apdu_exchange",a):
            d,p=self.preview("contactless")
        self.assertEqual(rf,[("26",7),("9320",16),("937008A1B2C3D8C7B8",72),("E050BCA5",32)])
        self.assertEqual(len(apdu),5);self.assertEqual(apdu[0],cl.ppse_command())
        self.assertEqual(d["emv"],emv.example());self.assertEqual(d["steps"][-1]["result"],"READY")
    def test_no_card_blocks(self):
        d,p=self.preview("no_card")
        self.assertIsNone(p);self.assertEqual(d["blockReason"],"NO_CARD")
        self.assertFalse(d["canSend"]);self.assertIsNone(d["emv"])
        self.assertEqual([s["name"] for s in d["steps"]],["Montant saisi","REQA","Parcours interrompu"])
    def test_collision_stops_before_select(self):
        d,p=self.preview("collision")
        self.assertIsNone(p);self.assertEqual(d["blockReason"],"COLLISION")
        self.assertEqual(d["steps"][-2]["response"]["detail"]["firstCollisionBit"],27)
        self.assertNotIn("SELECT CL1",[s["name"] for s in d["steps"]])
    def test_amount_minor_and_identity(self):
        d,p=self.preview(amount="42,50")
        self.assertEqual(d["amount"],"42.50");self.assertEqual(d["emv"]["tags"]["9F02"],"000000004250")
        h=p.nexo.SaleToPOIRequest.MessageHeader
        self.assertEqual((h.SaleID,h.POIID,h.ServiceID),(j.SALE_ID,j.POI_BY_MODE["contact"],JID[:10]))
        self.assertEqual(p.nexo.SaleToPOIRequest.PaymentRequest.SaleData.SaleTransactionID.TransactionID,"TX-JNY-"+JID)
    def test_invalid_amount_and_limit(self):
        for a in ("0","-1","1.001","1e2","5000.01","12 34","NaN"):
            with self.assertRaises((SimulatorError,j.JourneyError)):self.preview(amount=a)
        self.assertEqual(self.preview(amount="5000")[0]["amount"],"5000.00")
    def test_preview_has_no_financial_decision(self):
        d,p=self.preview();self.assertIsNone(d["decision"]);self.assertFalse(d["canReplay"])
        self.assertNotIn("ISO 8583",[s["protocol"] for s in d["steps"]]);self.assertEqual(d["traceSource"],"LIVE_VIRTUAL")


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Database(Path(self.tmp.name)/"test.db");self.sim=PersistentISO8583Simulator(self.db)
        self.sid=self.sim.snapshot()["sessionId"];self.lab=j.JourneyLab()
    def prepare(self,**kw):
        request=JourneyPrepare.model_validate({"sessionId":self.sid,"mode":"contact","cardId":"DEMO-ACTIVE",
                                               "amount":"100","scenario":"normal"}|kw)
        return self.lab.prepare(self.db,request,lambda _:None)
    def send(self,d):
        return self.lab.send(self.db,self.sid,d["journeyId"],lambda _:None)
    def test_prepare_no_effect_on_register(self):
        before=self.sim.snapshot();gw=Gateway(self.db).snapshot();v=self.prepare()
        self.assertEqual(v["status"],"READY");self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(Gateway(self.db).snapshot(),gw);self.assertEqual(j.history(self.db)["operationCount"],0)
    def test_approval_single_gateway_and_iso_decision(self):
        v=self.prepare();d=self.send(v);decision=d["decision"];snap=self.sim.snapshot()
        self.assertEqual(decision["responseCode"],"00");self.assertEqual(decision["before"]["posted"],"500.00")
        self.assertEqual(decision["after"]["posted"],"400.00");self.assertEqual(decision["effect"],"DEBIT")
        self.assertEqual(snap["processedCount"],1);self.assertEqual(Gateway(self.db).snapshot()["operationCount"],1)
        self.assertEqual(len(snap["transactions"]),1);self.assertEqual(d["status"],"APPROVED")
        self.assertFalse(d["canSend"]);self.assertTrue(d["canReplay"])
        t=next(s for s in d["steps"] if s["name"]=="0200")
        self.assertEqual(t["request"]["fields"]["55"],v["emv"]["hex"])
        self.assertEqual(t["request"]["fields"]["4"],"000000010000")
        resp=next(s for s in d["steps"] if s["name"]=="0210")
        self.assertNotIn("55",resp["response"]["fields"])
        names=[s["name"] for s in d["steps"]]
        self.assertLess(names.index("0200"),names.index("0210"))
        self.assertLess(names.index("0210"),names.index("PaymentResponse"))
        self.assertLess(names.index("PaymentResponse"),names.index("Résultat terminal"))
    def test_contactless_purchase(self):
        d=self.send(self.prepare(mode="contactless"))
        self.assertEqual(d["decision"]["responseCode"],"00");self.assertIn("SELECT PPSE",[s["name"] for s in d["steps"]])
        self.assertEqual(d["decision"]["correlation"]["poiId"],j.POI_BY_MODE["contactless"])
    def test_double_send_exact_replay(self):
        v=self.prepare();a=self.send(v);b=self.send(v)
        self.assertFalse(a["replayed"]);self.assertTrue(b["replayed"])
        self.assertEqual(a["decision"]["correlation"],b["decision"]["correlation"])
        self.assertEqual(self.sim.snapshot()["cards"][0]["posted"],"400.00")
        self.assertEqual(j.history(self.db)["operationCount"],1)
    def test_concurrent_send_one_effect(self):
        v=self.prepare()
        with ThreadPoolExecutor(4) as pool:r=list(pool.map(lambda _:self.send(v),range(4)))
        self.assertEqual(sum(not x["replayed"] for x in r),1);self.assertEqual(self.sim.snapshot()["processedCount"],1)
        self.assertEqual(self.sim.snapshot()["cards"][0]["posted"],"400.00")
    def test_independent_drafts_unique_references(self):
        a,b=self.prepare(amount="10"),self.prepare(amount="20")
        self.assertNotEqual(a["journeyId"],b["journeyId"])
        with ThreadPoolExecutor(2) as pool:r=list(pool.map(self.send,(a,b)))
        self.assertEqual(len({x["decision"]["correlation"]["rrn"] for x in r}),2)
        self.assertEqual(self.sim.snapshot()["cards"][0]["posted"],"470.00")
    def test_view_cannot_mutate_draft(self):
        v=self.prepare();v["amount"]="400.00";v["gatewayRequest"]["cardId"]="DEMO-LOW";v["steps"].clear()
        d=self.send(v);self.assertEqual(d["amount"],"100.00");self.assertEqual(d["cardId"],"DEMO-ACTIVE")
        self.assertEqual(d["decision"]["after"]["posted"],"400.00")
    def test_blocked_never_financial(self):
        before=self.sim.snapshot()
        for mode in ("no_card","collision"):
            d=self.prepare(mode=mode)
            with self.assertRaises(j.JourneyError) as e:self.send(d)
            self.assertEqual(e.exception.code,"JOURNEY_NOT_READY")
        self.assertEqual(self.sim.snapshot(),before);self.assertEqual(j.history(self.db)["operationCount"],0)
    def test_decline_low_balance(self):
        d=self.send(self.prepare(cardId="DEMO-LOW"))
        self.assertEqual(d["decision"]["responseCode"],"51");self.assertEqual(d["decision"]["before"],d["decision"]["after"])
        self.assertEqual(d["decision"]["nexoResult"],"Failure");self.assertEqual(j.history(self.db)["operationCount"],1)
    def test_decline_expired_blocked_unknown(self):
        for card,code in (("DEMO-EXPIRED","54"),("DEMO-BLOCKED","05"),("DEMO-UNKNOWN","14")):
            d=self.send(self.prepare(cardId=card))
            self.assertEqual(d["decision"]["responseCode"],code);self.assertEqual(d["decision"]["effect"],"NONE")
    def test_forced_scenarios(self):
        before=self.sim.snapshot()["cards"]
        for scenario,rc in (("general_decline","05"),("issuer_unavailable","91"),("system_error","96"),("insufficient_funds","51")):
            d=self.send(self.prepare(scenario=scenario));self.assertEqual(d["decision"]["responseCode"],rc)
            self.assertEqual(d["decision"]["effect"],"NONE")
        self.assertEqual(self.sim.snapshot()["cards"],before)
    def test_forced_insufficient_funds_replay_and_original_balance(self):
        for mode in ("contact","contactless"):
            d=self.send(self.prepare(mode=mode,amount="1",scenario="insufficient_funds"))
            decision=d["decision"]
            self.assertEqual(decision["responseCode"],"51")
            self.assertEqual(decision["reason"],"SIMULATED_INSUFFICIENT_FUNDS")
            self.assertEqual(decision["before"],decision["after"])
            self.assertEqual(decision["before"]["available"],"500.00")
            self.assertEqual(decision["effect"],"NONE")
            self.assertEqual(decision["nexoResult"],"Failure")
            response=next(s["response"] for s in d["steps"] if s["name"]=="0210")
            self.assertEqual(response["fields"]["39"],"51")
            self.assertNotIn("38",response["fields"])
            newdb=Database(self.db.path);newlab=j.JourneyLab()
            saved=newlab.read(newdb,self.sid,d["revision"])
            self.assertEqual(saved["scenario"],"insufficient_funds")
            self.assertTrue(newlab.replay(newdb,self.sid,d["revision"],lambda _:None)["replayed"])
        self.assertEqual(self.sim.snapshot()["processedCount"],2)
        self.assertEqual(self.sim.snapshot()["transactions"],[])

    def test_offline_network_no_issuer_step(self):
        w=self.sim.prepare(self.sid,"0800",network_code="002")["request"]["wire"]
        self.sim.send(self.sid,w);d=self.send(self.prepare())
        self.assertEqual(d["decision"]["responseCode"],"91");self.assertEqual(d["decision"]["reason"],"NETWORK_OFFLINE")
        self.assertNotIn("ISSUER",[s["actor"] for s in d["steps"]])
    def test_read_and_replay_after_restart(self):
        d=self.send(self.prepare(mode="contactless"));db2=Database(self.db.path);newlab=j.JourneyLab()
        before=PersistentISO8583Simulator(db2).snapshot()
        x=newlab.read(db2,self.sid,d["revision"])
        self.assertEqual(x["traceSource"],"RECONSTRUCTED_VIRTUAL");self.assertTrue(x["readOnly"])
        self.assertEqual(x["decision"]["correlation"],d["decision"]["correlation"])
        self.assertEqual(x["gatewayRequest"],d["gatewayRequest"])
        self.assertEqual(PersistentISO8583Simulator(db2).snapshot(),before)
        replay=newlab.replay(db2,self.sid,d["revision"],lambda _:None)
        self.assertTrue(replay["replayed"]);self.assertEqual(replay["traceSource"],"RECONSTRUCTED_VIRTUAL")
        self.assertEqual(PersistentISO8583Simulator(db2).snapshot(),before)
    def test_read_decline_after_restart_replays_decline(self):
        d=self.send(self.prepare(scenario="general_decline"));newlab=j.JourneyLab()
        x=newlab.replay(Database(self.db.path),self.sid,d["revision"],lambda _:None)
        self.assertEqual(x["decision"]["responseCode"],"05");self.assertTrue(x["replayed"])
        self.assertEqual(self.sim.snapshot()["processedCount"],1)
    def test_history_excludes_other_gateway_and_reversal(self):
        g=Gateway(self.db)
        g.send(GatewayRequest.model_validate({"sessionId":self.sid,"cardId":"DEMO-ACTIVE","nexo":payment(amount="25")}))
        d=self.send(self.prepare(amount="20"));p=d["decision"]["correlation"]
        rev=reversal(p["poiTransactionId"],amount="5")
        rev["SaleToPOIRequest"]["MessageHeader"].update(SaleID=p["saleId"],POIID=p["poiId"])
        g.send(GatewayRequest.model_validate({"sessionId":self.sid,"nexo":rev}))
        h=j.history(self.db);self.assertEqual(h["operationCount"],1)
        self.assertEqual(h["recent"][0]["revision"],d["revision"])
        self.assertEqual(self.lab.read(self.db,self.sid,d["revision"])["decision"]["after"]["posted"],"455.00")
    def test_history_filters_same_marker_wrong_emv(self):
        v=self.prepare();p=v["gatewayRequest"];p["emvData"]=emv.example(tvr="demo_flag")["hex"]
        g=Gateway(self.db).send(GatewayRequest.model_validate(p))
        self.assertEqual(j.history(self.db)["operationCount"],0)
        with self.assertRaises(j.JourneyError):self.lab.read(self.db,self.sid,g["revision"])
    def test_read_unrelated_revision_not_found(self):
        g=Gateway(self.db).send(GatewayRequest.model_validate({"sessionId":self.sid,"cardId":"DEMO-ACTIVE","nexo":payment(amount="10")}))
        with self.assertRaises(j.JourneyError) as e:self.lab.read(self.db,self.sid,g["revision"])
        self.assertEqual(e.exception.status,404)
    def test_stale_session_after_reset(self):
        old=self.prepare();d=self.send(old);self.sim.reset(self.sid)
        with self.assertRaises(SimulatorError):self.send(old)
        with self.assertRaises(SimulatorError):self.lab.replay(self.db,self.sid,d["revision"],lambda _:None)
        self.assertEqual(j.history(self.db)["operationCount"],0)
    def test_expired_draft_and_saved_replay(self):
        d=self.prepare();sent=self.send(d)
        with patch.object(j,"IDLE_SECONDS",0):
            with self.assertRaises(j.JourneyError) as e:self.send(d)
            self.assertEqual(e.exception.code,"JOURNEY_NOT_FOUND")
            self.assertTrue(self.lab.replay(self.db,self.sid,sent["revision"],lambda _:None)["replayed"])
    def test_bounded_drafts(self):
        with patch.object(j,"MAX_DRAFTS",2):
            a=self.prepare();self.prepare();self.prepare()
            with self.assertRaises(j.JourneyError):self.send(a)
            self.assertEqual(self.sim.snapshot()["processedCount"],0)
    def test_validator_failure_no_effect(self):
        def reject(_):raise j.JourneyError("JOURNEY_TRACE_MISMATCH")
        d=self.prepare()
        with self.assertRaises(j.JourneyError):self.lab.send(self.db,self.sid,d["journeyId"],reject)
        self.assertEqual(self.sim.snapshot()["processedCount"],0)
        self.assertEqual(self.send(d)["decision"]["responseCode"],"00")
    def test_schema_unchanged(self):
        self.assertEqual(SCHEMA_VERSION,5)


class APITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory();self.db=Database(Path(self.tmp.name)/"test.db")
        self.sim=PersistentISO8583Simulator(self.db);self.sid=self.sim.snapshot()["sessionId"]
        self.patches=[patch.object(main,"database",self.db),patch.object(main,"journey_lab",j.JourneyLab()),patch.object(main,"iso8583_simulator",self.sim)]
        for p in self.patches:p.start()
        self.cli=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
    async def asyncTearDown(self):
        await self.cli.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    async def post(self,path,body,status=200):
        r=await self.cli.post("/api/journey/"+path,json=body);self.assertEqual(r.status_code,status,r.text);return r.json()
    def body(self,**kw):
        return {"sessionId":self.sid,"mode":"contactless","cardId":"DEMO-ACTIVE","amount":"100","scenario":"normal"}|kw
    async def test_complete_real_http_roundtrip(self):
        before=self.sim.snapshot();v=await self.post("prepare",self.body())
        self.assertEqual(v["status"],"READY");self.assertEqual(self.sim.snapshot(),before)
        d=await self.post("send",{"sessionId":self.sid,"journeyId":v["journeyId"]})
        self.assertEqual(d["decision"]["responseCode"],"00");self.assertEqual(d["decision"]["after"]["posted"],"400.00")
        v2=await self.post("send",{"sessionId":self.sid,"journeyId":v["journeyId"]});self.assertTrue(v2["replayed"])
        hist=await self.cli.get("/api/journey");self.assertEqual(hist.json()["operationCount"],1)
        self.assertEqual(hist.headers["cache-control"],"no-store")
        x=await self.cli.get("/api/journey/operations/"+str(d["revision"]),params={"sessionId":self.sid})
        self.assertEqual(x.status_code,200);self.assertEqual(x.json()["traceSource"],"RECONSTRUCTED_VIRTUAL")
        with patch.object(main,"journey_lab",j.JourneyLab()):
            r=await self.post("replay",{"sessionId":self.sid,"revision":d["revision"]})
            self.assertTrue(r["replayed"]);self.assertEqual(self.sim.snapshot()["processedCount"],1)
    async def test_forced_insufficient_funds_http(self):
        v=await self.post("prepare",self.body(scenario="insufficient_funds",amount="1"))
        d=await self.post("send",{"sessionId":self.sid,"journeyId":v["journeyId"]})
        self.assertEqual(d["decision"]["responseCode"],"51")
        self.assertEqual(d["decision"]["before"],d["decision"]["after"])
        self.assertEqual(d["decision"]["nexoResult"],"Failure")
        self.assertEqual((await self.cli.get("/api/journey")).json()["recent"][0]["scenario"],"insufficient_funds")

    async def test_blocked_and_invalid_contract(self):
        v=await self.post("prepare",self.body(mode="collision"))
        self.assertEqual(v["status"],"BLOCKED")
        r=await self.post("send",{"sessionId":self.sid,"journeyId":v["journeyId"]},409)
        self.assertEqual(r["code"],"JOURNEY_NOT_READY")
        self.assertEqual((await self.post("prepare",self.body(amount=100),400))["code"],"INVALID_REQUEST")
        self.assertEqual((await self.post("prepare",self.body(pan="9999000099990000"),400))["code"],"INVALID_REQUEST")
        self.assertEqual(self.sim.snapshot()["processedCount"],0)
    async def test_schema_unavailable_and_stale_session(self):
        with patch.object(main,"retailer_validator",None):
            r=await self.post("prepare",self.body(),503);self.assertEqual(r["code"],"SCHEMA_UNAVAILABLE")
        self.assertEqual((await self.post("prepare",self.body(sessionId=str(uuid4())),409))["code"],"ISO8583_SESSION_CHANGED")
    async def test_openapi_and_bad_history_query(self):
        s=(await self.cli.get("/openapi.json")).json();self.assertEqual(s["info"]["version"],"3.0.0")
        for path in ("/api/journey/prepare","/api/journey/send","/api/journey/replay","/api/journey/operations/{revision}"):
            self.assertIn(path,s["paths"])
        r=await self.cli.get("/api/journey/operations/1",params={"sessionId":self.sid})
        self.assertEqual(r.status_code,404)
        self.assertEqual((await self.cli.get("/api/journey?x=1")).status_code,400)
    async def test_lost_draft_with_no_record_cannot_send(self):
        r=await self.post("send",{"sessionId":self.sid,"journeyId":JID},404)
        self.assertEqual(r["code"],"JOURNEY_NOT_FOUND");self.assertEqual(self.sim.snapshot()["processedCount"],0)
