"""Type A logical fixtures, RF/APDU sequencing, concurrency and financial isolation."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import unittest

import httpx
from tests import _db_env
import main
from app.services import contactless as cl, smartcard as sc, emv_tlv as emv
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.storage import Database

REQA=("26",7)
ANTI=("9320",16)
SELECT_A=("937008A1B2C3D8C7B8",72)
RATS=("E050BCA5",32)
PPSE="00A404000E325041592E5359532E444446303100"
AID="00A4040006F04E45584F0100"
GPO="80A800000A8308000000010000097800"
READ="00B2010C00"
AC="80AE80001500000001000009782612300000000000000102030400"
APDUS=(PPSE,AID,GPO,READ,AC)
SINGLE_ACTIONS=("reqa","anticollision","select_uid","rats","ppse","select_aid","gpo","read_record","generate_ac")
STATES=("READY","UID_RESOLVED","SELECTED","ACTIVATED","PPSE_SELECTED","AID_SELECTED","GPO_DONE","RECORD_READ","AC_GENERATED")


class FrameTests(unittest.TestCase):
    def test_crc_a_known_halt_fixture(self):
        self.assertEqual(cl.crc_a(bytes.fromhex("5000")).hex().upper(),"57CD")
    def test_crc_a_known_rats_and_sak(self):
        self.assertEqual(cl.crc_a(bytes.fromhex("E050")).hex().upper(),"BCA5")
        self.assertEqual(cl.crc_a(bytes.fromhex("20")).hex().upper(),"FC70")
    def test_bcc_xor_and_bit_order(self):
        self.assertEqual(cl.uid_block(cl.UIDS[0]).hex().upper(),"08A1B2C3D8")
        self.assertEqual(cl.uid_block(cl.UIDS[1]).hex().upper(),"08A1B2C7DC")
        self.assertEqual(cl.bits(bytes.fromhex("26"),7),[0,1,1,0,0,1,0])
        self.assertEqual(cl.pack([0,1,1,0,0,1,0]),b"\x26")
    def test_anticollision_prefix_fixture(self):
        self.assertEqual(cl.anticollision_frame(cl.bits(bytes.fromhex(cl.UIDS[0]),27)),{"hex":"935308A1B203","bitLength":43})
        self.assertEqual(cl.anticollision_frame(cl.bits(bytes.fromhex(cl.UIDS[1]),27)),{"hex":"935308A1B207","bitLength":43})
    def test_parse_lengths_padding_invalid_hex(self):
        for h,n in (("XX",7),("A6",7),("0026",7),("26",0),("26",9),("26",True),("00"*10,80)):
            with self.assertRaises(cl.ContactlessError) as e:cl.parse_frame(h,n)
            self.assertEqual(e.exception.code,"CL_FRAME_FORMAT")
        self.assertEqual(cl.parse_frame("93 20",16),b"\x93\x20")
    def test_ppse_fixture(self):
        self.assertEqual(cl.ppse_command(),PPSE)
        self.assertEqual(cl.ppse_response().hex().upper(),"6F2D840E325041592E5359532E4444463031A51BBF0C1861164F06F04E45584F0150094E45584F2044454D4F870101")
    def test_ats_fixture(self):
        self.assertEqual(cl.ATS.hex().upper(),"067500400080")
        self.assertEqual(cl.ATS[0],len(cl.ATS))
        self.assertEqual(cl.ats_description()["crcA"],"909E")
        self.assertEqual(cl.ats_description()["fscBytes"],64)


class FieldTests(unittest.TestCase):
    def setUp(self):self.f=cl.VirtualField("single")
    def rf(self,h,n,result="OK"):
        r=self.f.rf_exchange(self.f.revision,h,n)["exchange"];self.assertEqual(r["result"],result);return r
    def apdu(self,h,sw="9000"):
        r=self.f.apdu_exchange(self.f.revision,h)["exchange"];self.assertEqual(r["sw"],sw);return r
    def activate(self):
        for h,n in (REQA,ANTI,SELECT_A,RATS):self.rf(h,n)
    def full(self):
        self.activate()
        for h in APDUS:self.apdu(h)
    def test_single_fixed_wire_and_states(self):
        expected=(("26",7,"0400",16),("9320",16,"08A1B2C3D8",40),
                  ("937008A1B2C3D8C7B8",72,"20FC70",24),("E050BCA5",32,"067500400080909E",64))
        for action,(h,n,out,b),state in zip(SINGLE_ACTIONS,expected,STATES):
            self.assertEqual(self.f.prepare(action)["frame"],{"hex":h,"bitLength":n})
            r=self.rf(h,n);self.assertEqual(self.f.state,state)
            self.assertEqual(r["response"],{"hex":out,"bitLength":b})
        for action,h,state in zip(SINGLE_ACTIONS[4:],APDUS,STATES[4:]):
            self.assertEqual(self.f.prepare(action)["apdu"],h);self.apdu(h);self.assertEqual(self.f.state,state)
        self.assertEqual(self.f.snapshot()["emv"],emv.example())
        self.assertEqual(self.f.snapshot()["atc"],1)
    def test_empty_field_no_response(self):
        self.f=cl.VirtualField("empty");r=self.rf(*REQA,"NO_CARD")
        self.assertIsNone(r["response"]);self.assertEqual(self.f.state,"FIELD_READY")
        self.assertIsNone(self.f.snapshot()["atqa"])
    def test_two_cards_collision_both_branches(self):
        for uid in cl.UIDS:
            self.f=cl.VirtualField("collision");self.rf(*REQA);r=self.rf(*ANTI,"COLLISION")
            self.assertEqual(r["detail"]["firstCollisionBit"],27)
            self.assertEqual(r["response"],{"hex":"08A1B203","bitLength":26})
            p=self.f.prepare("resolve",target=uid)["frame"];r=self.rf(p["hex"],p["bitLength"])
            self.assertEqual(r["response"]["bitLength"],13)
            # Reconstruct the complete transmitted bits, then BCC separately.
            known=cl.bits(bytes.fromhex(p["hex"])[2:],27)
            reconstructed=cl.pack(known+cl.bits(bytes.fromhex(r["response"]["hex"]),13))
            self.assertEqual(reconstructed,cl.uid_block(uid))
            self.assertEqual(self.f.state,"UID_RESOLVED");self.assertEqual(self.f.resolved,uid)
            p=self.f.prepare("select_uid")["frame"];self.rf(p["hex"],p["bitLength"])
            self.assertEqual(self.f.selected,uid)
    def test_prefix_can_narrow_to_no_match(self):
        self.f=cl.VirtualField("collision");self.rf(*REQA);self.rf(*ANTI,"COLLISION")
        r=self.rf("932100",17,"COLLISION");self.assertEqual(r["detail"]["knownBits"],1)
        r=self.rf("932101",17,"NO_MATCH");self.assertIsNone(r["request"])
        self.assertEqual(self.f.state,"COLLISION")
    def test_invalid_nvb(self):
        self.rf(*REQA);self.rf("9338",16,"FRAME_ERROR")
    def test_select_before_uid_resolved(self):
        self.rf(*REQA);self.rf(*SELECT_A,"STATE_ERROR");self.assertEqual(self.f.state,"READY")
    def test_crc_select_error(self):
        self.rf(*REQA);self.rf(*ANTI);self.rf(SELECT_A[0][:-2]+"00",72,"CRC_ERROR")
        self.assertEqual(self.f.state,"UID_RESOLVED")
    def test_bcc_error_with_valid_crc(self):
        self.rf(*REQA);self.rf(*ANTI)
        bad=cl.with_crc(bytes.fromhex("937008A1B2C3D9")).hex().upper()
        self.rf(bad,72,"BCC_ERROR");self.assertIsNone(self.f.selected)
    def test_wrong_uid_valid_bcc_crc(self):
        self.rf(*REQA);self.rf(*ANTI)
        h=cl.with_crc(bytes.fromhex("9370")+cl.uid_block(cl.UIDS[1])).hex().upper()
        self.rf(h,72,"NO_MATCH");self.assertIsNone(self.f.selected)
    def test_rats_crc_and_state(self):
        self.rf(*RATS,"STATE_ERROR")
        self.rf(*REQA);self.rf(*ANTI);self.rf(*SELECT_A)
        self.rf("E050BC00",32,"CRC_ERROR")
        self.assertIsNone(self.f.ats)
        self.rf(*RATS);self.assertEqual(self.f.state,"ACTIVATED")
    def test_unsupported_rats_parameters(self):
        self.rf(*REQA);self.rf(*ANTI);self.rf(*SELECT_A)
        self.rf(cl.with_crc(bytes.fromhex("E080")).hex().upper(),32,"FRAME_ERROR")
    def test_pre_activation_apdu(self):
        r=self.f.apdu_exchange(0,PPSE)["exchange"]
        self.assertEqual(r["result"],"NOT_ACTIVATED");self.assertIsNone(r["sw"]);self.assertIsNone(r["response"])
        self.assertEqual(self.f.state,"FIELD_READY")
    def test_require_ppse_in_demo_profile(self):
        self.activate();self.apdu(AID,"6985");self.assertEqual(self.f.state,"ACTIVATED")
    def test_ppse_le_wrong_no_effect(self):
        self.activate();self.apdu(PPSE[:-2]+"01","6C2F");self.assertFalse(self.f.ppse)
        self.apdu(PPSE);self.assertTrue(self.f.ppse)
    def test_wrong_aid_after_ppse(self):
        self.activate();self.apdu(PPSE);self.apdu(AID.replace("F04E45584F01","F04E45584F02"),"6A82")
        self.assertEqual(self.f.state,"PPSE_SELECTED")
    def test_invalid_order_apdu(self):
        self.activate();self.apdu(PPSE);self.apdu(AID);self.apdu(READ,"6985")
        self.assertEqual(self.f.state,"AID_SELECTED")
    def test_duplicate_ac_no_atc_increase(self):
        self.full();self.apdu(AC,"6985");self.assertEqual(self.f.snapshot()["atc"],1)
        self.assertEqual(self.f.snapshot()["emv"],emv.example())
    def test_new_ppse_invalidates_export(self):
        self.full();self.apdu(PPSE);self.assertIsNone(self.f.snapshot()["emv"]);self.assertEqual(self.f.snapshot()["atc"],1)
    def test_reset_preserves_atc_and_clears_link(self):
        self.full();self.f.reset(self.f.revision);d=self.f.snapshot()
        self.assertEqual(d["state"],"FIELD_READY");self.assertIsNone(d["ats"]);self.assertIsNone(d["emv"])
        self.assertEqual(d["cards"][0]["atc"],1)
        self.full();self.assertEqual(self.f.snapshot()["emv"]["tags"]["9F36"],"0002")
    def test_atc_is_per_card(self):
        self.f=cl.VirtualField("collision")
        for uid in cl.UIDS:
            self.rf(*REQA);self.rf(*ANTI,"COLLISION")
            for action in ("resolve","select_uid","rats"):
                p=self.f.prepare(action,target=uid if action=="resolve" else None)["frame"];self.rf(p["hex"],p["bitLength"])
            for h in APDUS:self.apdu(h)
            self.assertEqual(self.f.snapshot()["atc"],1);self.f.reset(self.f.revision)
        self.assertEqual([x["atc"] for x in self.f.snapshot()["cards"]],[1,1])
    def test_custom_values_and_mismatch(self):
        self.activate();self.apdu(PPSE);self.apdu(AID)
        self.apdu(self.f.prepare("gpo",amount_minor="000000004250",currency="840")["apdu"])
        self.apdu(READ);self.apdu(AC,"6A80")
        self.apdu(self.f.prepare("generate_ac",tvr="demo_flag")["apdu"])
        tags=self.f.snapshot()["emv"]["tags"];self.assertEqual(tags["9F02"],"000000004250");self.assertEqual(tags["5F2A"],"0840")
        self.assertNotEqual(tags["95"],"0000000000")
    def test_prepare_no_effect_and_params(self):
        before=self.f.snapshot();self.f.prepare("reqa");self.assertEqual(self.f.snapshot(),before)
        with self.assertRaises(cl.ContactlessError):self.f.prepare("rats")
        with self.assertRaises(cl.ContactlessError):self.f.prepare("reqa",currency="978")
    def test_input_rejection_does_not_increment_revision(self):
        with self.assertRaises(cl.ContactlessError):self.f.rf_exchange(0,"FF",7)
        self.assertEqual(self.f.revision,0)
        self.rf("AA",8,"FRAME_ERROR");self.assertEqual(self.f.revision,1)
    def test_redact_unsupported_apdu(self):
        self.activate();self.apdu(PPSE)
        r=self.apdu("00200000089999000099990000","6D00")
        self.assertNotIn("9999000099990000",str(r))
    def test_bounded_history_and_limit(self):
        for _ in range(cl.MAX_EXCHANGES):self.rf("AA",8,"FRAME_ERROR")
        self.assertEqual(len(self.f.history),cl.MAX_HISTORY)
        with self.assertRaises(cl.ContactlessError) as e:self.f.rf_exchange(self.f.revision,*REQA)
        self.assertEqual(e.exception.code,"CL_SESSION_LIMIT")


class LabTests(unittest.TestCase):
    def test_isolation_and_stale_revision(self):
        lab=cl.ContactlessLab();a=lab.create("single");b=lab.create("collision")
        lab.rf_exchange(a["sessionId"],0,*REQA)
        self.assertEqual(lab.snapshot(b["sessionId"])["state"],"FIELD_READY")
        with self.assertRaises(cl.ContactlessError) as e:lab.rf_exchange(a["sessionId"],0,*REQA)
        self.assertEqual(e.exception.status,409)
    def test_eviction_and_idle(self):
        lab=cl.ContactlessLab()
        with patch.object(cl,"MAX_SESSIONS",2):
            a=lab.create("single");b=lab.create("single");lab.snapshot(a["sessionId"]);lab.create("empty")
            with self.assertRaises(cl.ContactlessError):lab.snapshot(b["sessionId"])
            self.assertEqual(lab.snapshot(a["sessionId"])["state"],"FIELD_READY")
        with patch.object(cl,"IDLE_SECONDS",0):
            with self.assertRaises(cl.ContactlessError) as e:lab.snapshot(a["sessionId"])
            self.assertEqual(e.exception.status,404)
    def test_concurrent_revision_exactly_one(self):
        lab=cl.ContactlessLab();sid=lab.create("single")["sessionId"]
        def f(_):
            try:return lab.rf_exchange(sid,0,*REQA)["exchange"]["result"]
            except cl.ContactlessError as e:return e.code
        with ThreadPoolExecutor(4) as pool:r=list(pool.map(f,range(4)))
        self.assertEqual(r.count("OK"),1);self.assertEqual(r.count("CL_REVISION_CONFLICT"),3)


class APITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory();self.db=Database(Path(self.tmp.name)/"test.db");self.sim=PersistentISO8583Simulator(self.db)
        self.patches=[patch.object(main,"database",self.db),patch.object(main,"contactless_lab",cl.ContactlessLab()),patch.object(main,"iso8583_simulator",self.sim)]
        for p in self.patches:p.start()
        self.cli=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
    async def asyncTearDown(self):
        await self.cli.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    async def post(self,path,body,status=200):
        r=await self.cli.post("/api/contactless/"+path,json=body);self.assertEqual(r.status_code,status,r.text);return r.json()
    async def test_complete_real_http_and_explicit_de55_payment(self):
        before=self.sim.snapshot();c=await self.post("session",{"mode":"collision"})
        actions=("reqa","anticollision","resolve",*SINGLE_ACTIONS[2:])
        for action in actions:
            ref={"sessionId":c["sessionId"],"revision":c["revision"]}
            p=await self.post("prepare",ref|{"action":action}|({"target":cl.UIDS[1]} if action=="resolve" else {}))
            if p["layer"]=="RF":r=await self.post("rf/exchange",ref|p["frame"])
            else:r=await self.post("apdu/exchange",ref|{"apdu":p["apdu"]})
            self.assertEqual(r["exchange"]["result"],"COLLISION" if action=="anticollision" else "OK");c=r["state"]
        self.assertEqual(c["selectedUid"],cl.UIDS[1]);self.assertEqual(c["emv"],emv.example())
        self.assertEqual(self.sim.snapshot(),before)
        req={"sessionId":before["sessionId"],"mti":"0200","cardId":"DEMO-ACTIVE","amount":"100","emvData":c["emv"]["hex"]}
        a=await self.cli.post("/api/iso8583/simulator/prepare",json=req);self.assertEqual(a.status_code,200,a.text)
        self.assertEqual(self.sim.snapshot(),before)
        body={"sessionId":before["sessionId"],"wire":a.json()["request"]["wire"]}
        b=await self.cli.post("/api/iso8583/simulator/send",json=body);self.assertEqual(b.status_code,200,b.text)
        self.assertEqual(b.json()["after"]["posted"],"400.00")
        self.assertEqual(b.json()["request"]["fields"]["55"],c["emv"]["hex"])
        self.assertTrue(PersistentISO8583Simulator(Database(self.db.path)).send(body["sessionId"],body["wire"])["replayed"])
    async def test_api_contract_profile_read_reset_stale_and_openapi(self):
        p=(await self.cli.get("/api/contactless/profile")).json();self.assertEqual(p["cascadeLevel"],1)
        c=await self.post("session",{});ref={"sessionId":c["sessionId"],"revision":0}
        await self.post("rf/exchange",ref|{"hex":"26","bitLength":7})
        self.assertEqual((await self.post("reset",ref,409))["code"],"CL_REVISION_CONFLICT")
        g=await self.cli.get("/api/contactless/session",params={"sessionId":c["sessionId"]})
        self.assertEqual(g.json()["state"],"READY");self.assertEqual(g.headers["cache-control"],"no-store")
        self.assertEqual((await self.post("reset",ref|{"revision":1}))["state"],"FIELD_READY")
        r=await self.cli.get("/api/contactless/session",params={"sessionId":str(uuid4())});self.assertEqual(r.status_code,404)
        s=(await self.cli.get("/openapi.json")).json();self.assertEqual(s["info"]["version"],"3.0.0")
        self.assertIn("/api/contactless/rf/exchange",s["paths"])
    async def test_invalid_requests_are_safe(self):
        self.assertEqual((await self.post("session",{"mode":"real"},400))["code"],"INVALID_REQUEST")
        c=await self.post("session",{});ref={"sessionId":c["sessionId"],"revision":0}
        self.assertEqual((await self.post("rf/exchange",ref|{"hex":"FF","bitLength":7},400))["code"],"CL_FRAME_FORMAT")
        self.assertEqual((await self.post("rf/exchange",ref|{"hex":"26","bitLength":"7"},400))["code"],"INVALID_REQUEST")
        r=await self.cli.post("/api/contactless/session",content='{"mode":"single","mode":"collision"}',headers={"Content-Type":"application/json"})
        self.assertEqual(r.json()["code"],"INVALID_JSON")
