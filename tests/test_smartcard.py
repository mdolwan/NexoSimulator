"""Independent short APDU fixtures, state invariants, isolation and real API/DE55 crossing."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
import unittest
import httpx
from tests import _db_env
import main
from app.services import smartcard as sc, emv_tlv as emv
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.storage import Database

SELECT="00A4040006F04E45584F0100"
GPO="80A800000A8308000000010000097800"
READ="00B2010C00"
AC="80AE80001500000001000009782612300000000000000102030400"
FLOW=(SELECT,GPO,READ,AC)
STATES=("SELECTED","GPO_DONE","RECORD_READ","AC_GENERATED")
RESPONSES=("6F1E8406F04E45584F01A51450094E45584F2044454D4F9F38069F02065F2A029000",
           "80061800080101009000",
           "701D8C0F9F02065F2A029A039C0195059F37045F25032601015F24034912319000",
           "77149F2701809F360200019F2608DEADBEEFCAFEBABE9000")

class Parsers(unittest.TestCase):
    def reject(self,code,fn,*args):
        with self.assertRaises(sc.CardError) as e:fn(*args)
        self.assertEqual(e.exception.code,code)
    def test_atr_independent_fixture(self):
        d=sc.decode_atr("3B 84 01 44 45 4D 4F 86")
        self.assertEqual((d["ts"],d["t0"],d["protocols"],d["tckStatus"]),("3B","84",[1],"PASS"))
        self.assertEqual(d["historicalAscii"],"DEMO");self.assertEqual(d["interfaces"],[{"group":1,"fields":{"TD1":"01"}}])
    def test_atr_t0_no_checksum(self):
        self.assertEqual(sc.decode_atr("3B0444454D4F")["tckStatus"],"NOT_REQUIRED")
    def test_atr_interface_chain(self):
        d=sc.decode_atr("3B80810100");self.assertEqual(len(d["interfaces"]),2);self.assertEqual(d["protocols"],[1])
    def test_inverse_logical(self):
        self.assertEqual(sc.decode_atr("3F00")["convention"],"inverse (octets logiques)")
    def test_checksum(self):
        self.reject("CARD_ATR_CHECKSUM",sc.decode_atr,"3B840144454D4F85")
    def test_atr_lengths_and_ts(self):
        for h in ("3B","0000","3B80","3B840144454D4F","3B0000"):
            self.reject("CARD_ATR_FORMAT",sc.decode_atr,h)
    def test_hex_rejection(self):
        for h in ("","XG","A","ＡＡ","AA\u00a0BB","AA"*34):
            self.reject("CARD_HEX_FORMAT",sc.decode_atr,h)
        self.reject("CARD_HEX_FORMAT",sc.parse_apdu,"00"*262)
    def test_short_cases(self):
        for h,case,lc,le in [("00A40000","1",None,None),(READ,"2S",None,256),(SELECT[:-2],"3S",6,None),(SELECT,"4S",6,256)]:
            self.assertEqual((sc.parse_apdu(h).case,sc.parse_apdu(h).summary()["lc"],sc.parse_apdu(h).le),(case,lc,le))
    def test_apdu_bad_framing(self):
        for h in ("00A4","00A4040006F0","00A4040001010000"):
            self.reject("CARD_APDU_LENGTH",sc.parse_apdu,h)
        self.reject("CARD_APDU_EXTENDED",sc.parse_apdu,"00A40400000001")
    def test_redact_unknown_body(self):
        a=sc.parse_apdu("0020000004DEADBEEF")
        self.assertIsNone(a.summary()["data"]);self.assertIsNone(a.summary()["hex"])
        self.assertEqual(a.summary()["dataLength"],4)
    def test_maximum_case4(self):
        self.assertEqual(sc.parse_apdu("00A40000FF"+"AA"*255+"00").summary()["byteLength"],261)

class CardTests(unittest.TestCase):
    def setUp(self):self.c=sc.VirtualCard()
    def send(self,h,sw="9000"):
        r=self.c.exchange(self.c.revision,h);self.assertEqual(r["exchange"]["sw"],sw);return r
    def advance(self,n):
        for h in FLOW[:n]:self.send(h)
    def test_exact_fixtures(self):
        for action,h,state,resp in zip(["select","gpo","read_record","generate_ac"],FLOW,STATES,RESPONSES):
            self.assertEqual(self.c.prepare(action),h)
            r=self.send(h);self.assertEqual(r["state"]["state"],state);self.assertEqual(r["exchange"]["response"]["hex"],resp)
        self.assertEqual(self.c.export,emv.example())
        self.assertEqual(self.c.atc,1)
    def test_out_of_order(self):
        for h in FLOW[1:]:self.send(h,"6985")
        self.assertEqual((self.c.state,self.c.atc),(sc.STATE_IDLE,0))
    def test_wrong_aid_header_cla_and_ins(self):
        self.send(SELECT.replace("F04E45584F01","F04E45584F02"),"6A82")
        self.send(SELECT.replace("00A40400","00A40000"),"6A86")
        self.send("FFA40000","6E00");self.send("0020000004DEADBEEF","6D00")
        self.assertIsNone(self.c.history[0]["command"]["data"])
    def test_wrong_le_select(self):
        self.send(SELECT[:-2]+"01","6C20");self.assertEqual(self.c.state,sc.STATE_IDLE)
    def test_bad_gpo_data(self):
        self.advance(1)
        for h in (GPO.replace("8308","8408"),GPO.replace("0978","0999"),GPO.replace("000000010000","000000000000")):self.send(h,"6A80")
        self.assertEqual(self.c.state,sc.STATE_SELECTED)
    def test_wrong_record(self):
        self.advance(2);self.send("00B2020C00","6A83");self.send("00B2010D00","6A86")
        self.assertEqual(self.c.state,sc.STATE_GPO)
    def test_ac_mismatch_and_bad_values(self):
        self.advance(3)
        for h in (AC.replace("000000010000","000000010001"),AC.replace("0978","0840"),AC.replace("01020304","00000000")):self.send(h,"6A80")
        self.assertEqual(self.c.atc,0);self.assertIsNone(self.c.export)
    def test_ac_short_le_no_mutation(self):
        self.advance(3);self.send(AC[:-2]+"01","6C16");self.assertEqual(self.c.atc,0)
        self.send(AC);self.assertEqual(self.c.atc,1)
    def test_duplicate_ac_and_reset(self):
        self.advance(4);self.send(AC,"6985");self.assertEqual(self.c.atc,1)
        self.c.reset(self.c.revision);self.assertIsNone(self.c.export);self.assertEqual(self.c.state,sc.STATE_IDLE)
        self.advance(4);self.assertEqual(self.c.export["tags"]["9F36"],"0002")
    def test_new_select_clears_previous_export(self):
        self.advance(4);self.send(SELECT);self.assertIsNone(self.c.export);self.assertEqual(self.c.atc,1)
    def test_custom_gpo_and_tvr(self):
        self.send(SELECT);self.send(self.c.prepare("gpo","000000004250","840"));self.send(READ)
        self.send(self.c.prepare("generate_ac",tvr="demo_flag"))
        self.assertEqual(self.c.export["tags"]["9F02"],"000000004250")
        self.assertEqual(self.c.export["tags"]["5F2A"],"0840")
        self.assertNotEqual(self.c.export["tags"]["95"],"0000000000")
    def test_prepare_no_effect(self):
        before=self.c.snapshot();self.c.prepare("select")
        self.assertEqual(self.c.snapshot(),before)
        with self.assertRaises(sc.CardError):self.c.prepare("generate_ac")
        with self.assertRaises(sc.CardError):self.c.prepare("select",amount_minor="000000000100")
    def test_invalid_transport_vs_card_framing(self):
        with self.assertRaises(sc.CardError):self.c.exchange(0,"XX")
        self.assertEqual(self.c.revision,0)
        self.send("00A4","6700");self.assertEqual(self.c.revision,1)
    def test_bounded_history_and_revision(self):
        for _ in range(sc.MAX_EXCHANGES):self.send("00200000","6D00")
        self.assertEqual(len(self.c.history),sc.MAX_HISTORY)
        with self.assertRaises(sc.CardError) as e:self.c.exchange(self.c.revision,SELECT)
        self.assertEqual(e.exception.code,"CARD_SESSION_LIMIT")

class LabTests(unittest.TestCase):
    def test_isolated_cards_and_stale_revision(self):
        lab=sc.SmartcardLab();a,b=lab.create(),lab.create()
        lab.exchange(a["sessionId"],0,SELECT)
        self.assertEqual(lab.snapshot(b["sessionId"])["state"],sc.STATE_IDLE)
        with self.assertRaises(sc.CardError) as e:lab.exchange(a["sessionId"],0,SELECT)
        self.assertEqual(e.exception.code,"CARD_REVISION_CONFLICT")
    def test_session_limit_and_eviction(self):
        lab=sc.SmartcardLab();a=lab.create()
        with patch.object(sc,"MAX_SESSIONS",2):
            b=lab.create();lab.snapshot(a["sessionId"]);lab.create()
            with self.assertRaises(sc.CardError):lab.snapshot(b["sessionId"])
            self.assertEqual(lab.snapshot(a["sessionId"])["atc"],0)
    def test_idle_expiry(self):
        lab=sc.SmartcardLab();a=lab.create()
        with patch.object(sc,"IDLE_SECONDS",0):
            with self.assertRaises(sc.CardError) as e:lab.snapshot(a["sessionId"])
        self.assertEqual(e.exception.status,404)
    def test_concurrent_revision(self):
        lab=sc.SmartcardLab();sid=lab.create()["sessionId"]
        def f(_):
            try:return lab.exchange(sid,0,SELECT)["exchange"]["sw"]
            except sc.CardError as e:return e.code
        with ThreadPoolExecutor(4) as pool:r=list(pool.map(f,range(4)))
        self.assertEqual(r.count("9000"),1);self.assertEqual(r.count("CARD_REVISION_CONFLICT"),3)

class APITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory();self.db=Database(Path(self.tmp.name)/"test.db");self.sim=PersistentISO8583Simulator(self.db)
        self.patches=[patch.object(main,"database",self.db),patch.object(main,"card_lab",sc.SmartcardLab()),patch.object(main,"iso8583_simulator",self.sim)]
        for p in self.patches:p.start()
        self.cli=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
    async def asyncTearDown(self):
        await self.cli.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    async def post(self,path,body,status=200):
        r=await self.cli.post("/api/smartcard/"+path,json=body);self.assertEqual(r.status_code,status,r.text);return r.json()
    async def test_complete_real_http_flow_and_financial_boundary(self):
        before=self.sim.snapshot();c=await self.post("session",{})
        for action,h in zip(("select","gpo","read_record","generate_ac"),FLOW):
            ref={"sessionId":c["sessionId"],"revision":c["revision"]}
            p=await self.post("prepare",ref|{"action":action});self.assertEqual(p["apdu"],h)
            r=await self.post("exchange",ref|{"apdu":h});self.assertEqual(r["exchange"]["sw"],"9000");c=r["state"]
        self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(c["emv"]["hex"],emv.example()["hex"])
        req={"sessionId":before["sessionId"],"mti":"0200","cardId":"DEMO-ACTIVE","amount":"100","emvData":c["emv"]["hex"]}
        a=await self.cli.post("/api/iso8583/simulator/prepare",json=req);self.assertEqual(a.status_code,200,a.text)
        self.assertEqual(self.sim.snapshot(),before)
        body={"sessionId":before["sessionId"],"wire":a.json()["request"]["wire"]}
        b=await self.cli.post("/api/iso8583/simulator/send",json=body);self.assertEqual(b.status_code,200,b.text)
        self.assertEqual(b.json()["after"]["posted"],"400.00")
        self.assertEqual(b.json()["request"]["fields"]["55"],c["emv"]["hex"])
        self.assertTrue(PersistentISO8583Simulator(Database(self.db.path)).send(body["sessionId"],body["wire"])["replayed"])
    async def test_profile_atr_openapi(self):
        d=(await self.cli.get("/api/smartcard/profile")).json();self.assertEqual(d["aid"],sc.AID)
        self.assertEqual((await self.post("atr/decode",{"hex":sc.ATR}))["tckStatus"],"PASS")
        self.assertEqual((await self.post("atr/decode",{"hex":"3B840144454D4F85"},400))["code"],"CARD_ATR_CHECKSUM")
        s=(await self.cli.get("/openapi.json")).json()
        self.assertEqual(s["info"]["version"],"3.0.0");self.assertIn("/api/smartcard/exchange",s["paths"])
    async def test_read_reset_and_revision_conflict(self):
        c=await self.post("session",{});ref={"sessionId":c["sessionId"],"revision":0}
        r=await self.post("exchange",ref|{"apdu":SELECT});self.assertEqual(r["state"]["revision"],1)
        self.assertEqual((await self.post("reset",ref,409))["code"],"CARD_REVISION_CONFLICT")
        g=await self.cli.get("/api/smartcard/session",params={"sessionId":c["sessionId"]});self.assertEqual(g.json()["state"],sc.STATE_SELECTED)
        self.assertEqual((await self.post("reset",ref|{"revision":1}))["state"],sc.STATE_IDLE)
        self.assertEqual((await self.cli.get("/api/smartcard/session",params={"sessionId":str(uuid4())})).status_code,404)
    async def test_no_unknown_command_payload_echo(self):
        h="00200000089999000099990000";d=await self.post("apdu/decode",{"hex":h});self.assertIsNone(d["command"]["data"])
        c=await self.post("session",{});r=await self.post("exchange",{"sessionId":c["sessionId"],"revision":0,"apdu":h})
        self.assertNotIn("9999000099990000",str(r));self.assertEqual(r["exchange"]["sw"],"6D00")
    async def test_reject_invalid_contract(self):
        self.assertEqual((await self.post("session",{"unknown":"test"},400))["code"],"INVALID_REQUEST")
        r=await self.cli.post("/api/smartcard/atr/decode",content='{"hex":"3B00","hex":"3B01"}',headers={"Content-Type":"application/json"})
        self.assertEqual(r.json()["code"],"INVALID_JSON")
