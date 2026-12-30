"""Closed EMV data lab, independent byte fixtures, ISO/Gateway integration and compatibility."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4
import sqlite3
import unittest

import httpx
from tests import _db_env
import main
from tests.test_retailer import payment, reversal
from app.services import emv_tlv as emv, iso8583_codec as iso
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.services.gateway import Gateway, GatewayError
from app.gateway_models import GatewayRequest
from app.storage import Database, StorageError, TABLES

FIXTURE=("82021800950500000000009A032612309C01005F2A020978"
         "9F02060000000100009F03060000000000009F1A020250"
         "9F2608DEADBEEFCAFEBABE9F2701809F360200019F370401020304")

class TLVTests(unittest.TestCase):
    def reject(self,code,fn,*args,**kwargs):
        with self.assertRaises(emv.EMVError) as err:fn(*args,**kwargs)
        self.assertEqual(err.exception.code,code)

    def test_independent_fixture_and_byte_offsets(self):
        data=emv.decode(FIXTURE)
        self.assertEqual(data["byteLength"],74)
        self.assertEqual(data["tags"]["9F02"],"000000010000")
        self.assertTrue(data["flat"] and data["de55Ready"])
        self.assertEqual(data["cryptographicValidation"],"NOT_PERFORMED")
        self.assertEqual(data["elements"][0],{"tag":"82","offset":0,"length":2,"valueOffset":2,
            "constructed":False,"label":"Application Interchange Profile","value":"1800","meaning":"AIP : capacités fictives."})
        raw=bytes.fromhex(FIXTURE)
        for node in data["elements"]:
            self.assertEqual(raw[node["valueOffset"]:node["valueOffset"]+node["length"]].hex().upper(),node["value"])
        self.assertEqual(emv.example()["hex"],FIXTURE)

    def test_hex_whitespace_case_and_roundtrip(self):
        text=" ".join(FIXTURE[i:i+2].lower() for i in range(0,len(FIXTURE),2))
        d=emv.decode(text)
        self.assertEqual(d["hex"],FIXTURE)
        self.assertEqual(emv.encode([{"tag":k,"value":v} for k,v in d["tags"].items()]),d)

    def test_constructed_70_and_77(self):
        for tag in ("70","77"):
            d=emv.decode(tag+"4A"+FIXTURE)
            self.assertEqual(d,emv.example(template=tag))
            self.assertEqual(d["byteLength"],76)
            self.assertTrue(d["elements"][0]["constructed"])
            self.assertEqual(d["elements"][0]["children"][0]["offset"],2)
            self.assertEqual(d["tags"],emv.example()["tags"])
            self.assertFalse(d["de55Ready"])
            self.reject("EMV_DE55_INCOMPLETE",emv.validate_de55,d["hex"],"000000010000","978")

    def test_partial_tlv_valid_but_not_de55(self):
        d=emv.decode("9F0206000000010000")
        self.assertEqual(len(d["missingTags"]),11)
        self.assertFalse(d["de55Ready"])
        self.reject("EMV_DE55_INCOMPLETE",emv.validate_de55,d["hex"],"000000010000","978")

    def test_invalid_hex_and_limit(self):
        for value in ("","9","XYZ","９Ｆ","9F\u00a002"):
            self.reject("EMV_HEX_FORMAT",emv.decode,value)
        self.reject("EMV_SIZE_LIMIT",emv.decode,"AB"*257)

    def test_tag_structure_and_truncation(self):
        self.reject("EMV_TRUNCATED",emv.decode,"9F")
        self.reject("EMV_TAG_FORMAT",emv.decode,"9F8001")
        self.reject("EMV_TAG_FORMAT",emv.decode,"00")
        self.reject("EMV_TRUNCATED",emv.decode,"9F02")
        self.reject("EMV_TRUNCATED",emv.decode,"9F02060000")
        self.reject("EMV_TRUNCATED",emv.decode,FIXTURE[:-2])

    def test_ber_length_forms(self):
        for text in ("9F0280","9F028106000000010000","9F02820006000000010000","9F0283"):
            self.reject("EMV_LENGTH_FORMAT",emv.decode,text)
        self.reject("EMV_TRUNCATED",emv.decode,"778180")
        self.reject("EMV_SIZE_LIMIT",emv.decode,"77820101")
        self.reject("EMV_VALUE_LENGTH",emv.decode,"8200")

    def test_duplicate_and_template_layout(self):
        self.reject("EMV_DUPLICATE_TAG",emv.decode,"8202180082021800")
        self.reject("EMV_TEMPLATE_LAYOUT",emv.decode,"7706700482021800")
        self.reject("EMV_TEMPLATE_LAYOUT",emv.decode,"77048202180082021800")
        self.reject("EMV_TEMPLATE_LAYOUT",emv.decode,"82021800770482021800")
        self.reject("EMV_DUPLICATE_TAG",emv.encode,[{"tag":"82","value":"1800"}]*2)

    def test_sensitive_unknown_tags_never_accepted(self):
        for text in ("5A029999","57029999","5F20024444","9F1002ABCD","9F3403010203","DF0101AA"):
            with self.assertRaises(emv.EMVError) as err:emv.decode(text)
            self.assertEqual(err.exception.code,"EMV_TAG_UNSUPPORTED");self.assertIsNone(err.exception.tag)

    def test_value_length_and_bcd(self):
        self.reject("EMV_VALUE_LENGTH",emv.decode,"9F02050000000100")
        self.reject("EMV_VALUE_INVALID",emv.decode,"9F0206A00000010000")
        self.reject("EMV_VALUE_INVALID",emv.decode,"9F0206000000000000")
        self.reject("EMV_VALUE_INVALID",emv.decode,"5F2A029978")
        self.reject("EMV_VALUE_INVALID",emv.decode,"9A03260230")
        self.reject("EMV_VALUE_INVALID",emv.decode,"9F36020000")
        self.reject("EMV_VALUE_INVALID",emv.decode,"9C0101")

    def test_synthetic_crypto_values_only(self):
        for tag,val in [("9F26","0000000000000000"),("9F37","00000000"),("9F27","40"),("9F03","000000000100")]:
            self.reject("EMV_VALUE_INVALID",emv.encode,[{"tag":tag,"value":val}])
        self.assertEqual(emv.example(tvr="demo_flag")["tags"]["95"],"8000000000")

    def test_consistency_checks(self):
        self.reject("EMV_DE55_AMOUNT_MISMATCH",emv.validate_de55,FIXTURE,"000000020000","978")
        self.reject("EMV_DE55_CURRENCY_MISMATCH",emv.validate_de55,FIXTURE,"000000010000","840")
        d=emv.example("000000002550","840")
        self.assertEqual(d["tags"]["9F02"],"000000002550")
        self.assertEqual(d["tags"]["5F2A"],"0840")
        self.assertEqual(emv.validate_de55(d["hex"],"000000002550","840"),d)

    def test_invalid_example(self):
        for amount in ("100","000000000000","00000001A000"):
            self.reject("EMV_VALUE_INVALID",emv.example,amount)

class WireTests(unittest.TestCase):
    def reject(self,code,mti,fields):
        with self.assertRaises(iso.CodecError) as e:iso.encode(mti,fields)
        self.assertEqual(e.exception.code,code);self.assertEqual(e.exception.field,55)

    def test_iso_bit_55_and_ascii_length_prefix(self):
        x=iso.example("0100");x["fields"]["55"]=FIXTURE
        encoded=iso.encode(**x)
        self.assertIn(55,encoded["activeFields"])
        self.assertEqual(encoded["wire"][-151:], "148"+FIXTURE)
        self.assertEqual(encoded["primaryBitmap"],"7220000108818200")
        self.assertEqual(iso.decode(encoded["wire"]),encoded)

    def test_wrong_amount_curr_and_flat_template(self):
        x=iso.example("0200");x["fields"]["55"]=FIXTURE
        x["fields"]["4"]="000000010001";self.reject("EMV_DE55_AMOUNT_MISMATCH",**x)
        x["fields"]["4"]="000000010000";x["fields"]["49"]="840";self.reject("EMV_DE55_CURRENCY_MISMATCH",**x)
        x["fields"]["49"]="978";x["fields"]["55"]="774A"+FIXTURE;self.reject("EMV_DE55_INCOMPLETE",**x)

    def test_de55_forbidden_on_response_reversal_network(self):
        for mti in ("0110","0210","0400","0420","0800"):
            x=iso.example(mti);x["fields"]["55"]=FIXTURE
            self.reject("ISO8583_FIELD_NOT_ALLOWED",**x)

    def test_de55_not_on_linked_purchase_refund(self):
        x=iso.example("0200");x["fields"]["55"]=FIXTURE;x["fields"]["90"]=iso.example("0400")["fields"]["90"]
        self.reject("EMV_DE55_OPERATION",**x)
        del x["fields"]["90"];x["fields"]["3"]="200000";self.reject("EMV_DE55_OPERATION",**x)

    def test_decode_checks_amount_tampering(self):
        p=iso.example("0200");p["fields"]["55"]=FIXTURE
        wire=iso.encode(**p)["wire"]
        wrong=wire[:44]+"000000020000"+wire[56:]
        with self.assertRaises(iso.CodecError) as e:iso.decode(wrong)
        self.assertEqual(e.exception.code,"EMV_DE55_AMOUNT_MISMATCH")


class FinancialTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"test.db";self.db=Database(self.path)
        self.sim=PersistentISO8583Simulator(self.db);self.g=Gateway(self.db);self.sid=self.sim.snapshot()["sessionId"]

    def prepare(self,mti="0100",amount="100",data=FIXTURE,card="DEMO-ACTIVE"):
        return self.sim.prepare(self.sid,mti,card_id=card,amount=amount,emv_data=data)["request"]["wire"]

    def p(self,amount="100",emvData=FIXTURE,scenario="normal",card="DEMO-ACTIVE"):
        return GatewayRequest.model_validate({"sessionId":self.sid,"cardId":card,"nexo":payment(amount=amount),"scenario":scenario,"emvData":emvData})

    def test_authorize_hold_and_response_without_echo(self):
        w=self.prepare();r=self.sim.send(self.sid,w)
        self.assertEqual(r["decision"],"APPROVED")
        self.assertEqual(r["after"]["posted"],"500.00");self.assertEqual(r["after"]["reserved"],"100.00")
        self.assertEqual(r["request"]["fields"]["55"],FIXTURE)
        self.assertNotIn("55",r["response"]["fields"])
        self.assertIn("cryptographie non vérifiée",str(r["trace"]))

    def test_prepare_mismatch_no_counter_or_balance_effect(self):
        before=self.sim.snapshot()
        with self.assertRaises(iso.CodecError) as e:self.prepare(amount="120")
        self.assertEqual(e.exception.code,"EMV_DE55_AMOUNT_MISMATCH")
        self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(iso.decode(self.prepare())["fields"]["11"],"000001")

    def test_invalid_send_no_decision(self):
        w=self.prepare();wrong=w[:44]+"000000020000"+w[56:]
        before=self.sim.snapshot()
        with self.assertRaises(iso.CodecError):self.sim.send(self.sid,wrong)
        self.assertEqual(self.sim.snapshot(),before)

    def test_persistent_de55_replay_and_saved_read(self):
        w=self.prepare("0200");a=self.sim.send(self.sid,w)
        self.assertEqual(a["after"]["posted"],"400.00")
        s=PersistentISO8583Simulator(Database(self.path))
        b=s.send(self.sid,w)
        self.assertTrue(b["replayed"])
        self.assertEqual(s.operation(self.sid,1)["decision"]["request"]["fields"]["55"],FIXTURE)
        self.assertEqual(s.snapshot()["cards"][0]["posted"],"400.00")
        self.assertEqual(s.snapshot()["processedCount"],1)

    def test_de55_declined_and_replay_no_effect(self):
        w=self.prepare("0200",card="DEMO-LOW");r=self.sim.send(self.sid,w)
        self.assertEqual(r["responseCode"],"51")
        self.assertEqual(r["before"],r["after"])
        s=PersistentISO8583Simulator(Database(self.path))
        self.assertTrue(s.send(self.sid,w)["replayed"])

    def test_emv_hold_can_capture_without_emv(self):
        r=self.sim.send(self.sid,self.prepare())
        w=self.sim.prepare(self.sid,"0200",original_rrn=r["transaction"]["rrn"],linked_action="capture",amount="80")["request"]["wire"]
        b=self.sim.send(self.sid,w)
        self.assertEqual(b["after"]["posted"],"420.00")
        self.assertEqual(b["after"]["reserved"],"0.00")
        self.assertNotIn("55",b["request"]["fields"])

    def test_concurrent_replay_only_one_purchase(self):
        w=self.prepare("0200")
        with ThreadPoolExecutor(4) as pool:
            outcomes=list(pool.map(lambda _:PersistentISO8583Simulator(Database(self.path)).send(self.sid,w),range(4)))
        self.assertEqual(sum(not x["replayed"] for x in outcomes),1)
        self.assertEqual(self.sim.snapshot()["cards"][0]["posted"],"400.00")

    def test_gateway_de55_roundtrip_reopen(self):
        p=self.p();a=self.g.send(p)
        self.assertEqual(a["iso8583"]["request"]["fields"]["55"],FIXTURE)
        self.assertEqual(a["iso8583"]["after"]["posted"],"400.00")
        self.assertEqual(a["request"]["emvData"],FIXTURE)
        g=Gateway(Database(self.path));b=g.send(p)
        self.assertTrue(b["replayed"]);self.assertEqual(a["nexoResponse"],b["nexoResponse"])
        self.assertEqual(g.snapshot()["operationCount"],1)

    def test_gateway_mismatch_atomic(self):
        before=self.sim.snapshot()
        with self.assertRaises(iso.CodecError):self.g.send(self.p(amount="101"))
        self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(self.g.snapshot()["operationCount"],0)

    def test_gateway_changed_emv_data_conflict(self):
        self.g.send(self.p())
        with self.assertRaises(GatewayError) as err:self.g.send(self.p(emvData=emv.example(tvr="demo_flag")["hex"]))
        self.assertEqual(err.exception.code,"SERVICE_ID_CONFLICT")

    def test_gateway_refund_rejects_emv_but_standard_refund_ok(self):
        a=self.g.send(self.p());body=reversal(a["correlation"]["poiTransactionId"],amount="25")
        pay=GatewayRequest.model_validate({"sessionId":self.sid,"nexo":body,"emvData":FIXTURE})
        with self.assertRaises(GatewayError) as err:self.g.send(pay)
        self.assertEqual(err.exception.code,"EMV_DE55_OPERATION")
        b=self.g.send(GatewayRequest.model_validate({"sessionId":self.sid,"nexo":body}))
        self.assertEqual(b["iso8583"]["after"]["posted"],"425.00")

    def test_storage_v3_compatible_migration(self):
        a=self.g.send(self.p(emvData=None))
        with self.db.transaction(write=True) as conn:
            before={k:[tuple(r) for r in conn.execute("SELECT * FROM "+k+" ORDER BY rowid")] for k in TABLES}
            conn.execute("PRAGMA user_version=3")
        d=Database(self.path)
        with d.transaction() as conn:
            after={k:[tuple(r) for r in conn.execute("SELECT * FROM "+k+" ORDER BY rowid")] for k in TABLES}
            self.assertEqual(after,before)
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],5)
        self.assertTrue(Gateway(d).send(self.p(emvData=None))["replayed"])

    def test_migration_rolls_back_on_invalid_gateway_verification(self):
        with self.db.transaction(write=True) as conn:conn.execute("PRAGMA user_version=3")
        with patch("app.services.gateway.verify_gateway",side_effect=StorageError()):
            with self.assertRaises(StorageError):Database(self.path)
        with closing(sqlite3.connect(self.path)) as conn:self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],3)


class APITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory();self.db=Database(Path(self.tmp.name)/"api.db")
        self.sim=PersistentISO8583Simulator(self.db);self.sid=self.sim.snapshot()["sessionId"]
        self.patches=[patch.object(main,"database",self.db),patch.object(main,"iso8583_simulator",self.sim)]
        for p in self.patches:p.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")

    async def asyncTearDown(self):
        await self.client.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    async def test_profile_encode_decode_example_and_openapi(self):
        p=(await self.client.get("/api/emv/profile")).json();self.assertEqual(len(p["tags"]),12)
        a=await self.client.post("/api/emv/example",json={"amountMinor":"000000010000"})
        self.assertEqual(a.status_code,200);self.assertEqual(a.json()["hex"],FIXTURE)
        b=await self.client.post("/api/emv/decode",json={"hex":FIXTURE});self.assertEqual(b.status_code,200)
        c=await self.client.post("/api/emv/encode",json={"elements":[{"tag":k,"value":v} for k,v in b.json()["tags"].items()]})
        self.assertEqual(c.json()["hex"],FIXTURE)
        self.assertIn("/api/emv/decode",(await self.client.get("/openapi.json")).json()["paths"])
        self.assertEqual(self.sim.snapshot()["processedCount"],0)

    async def test_safe_rejection_no_credential_data_echo(self):
        a=await self.client.post("/api/emv/decode",json={"hex":"5A089999000099990000"})
        self.assertEqual(a.status_code,400);self.assertEqual(a.json()["code"],"EMV_TAG_UNSUPPORTED")
        self.assertNotIn("9999000099990000",a.text)
        b=await self.client.post("/api/emv/decode",content='{"hex":"82","hex":"95"}',headers={"Content-Type":"application/json"})
        self.assertEqual(b.status_code,400);self.assertEqual(b.json()["code"],"INVALID_JSON")

    async def test_http_financial_and_mismatch(self):
        body={"sessionId":self.sid,"mti":"0100","cardId":"DEMO-ACTIVE","amount":"101","emvData":FIXTURE}
        a=await self.client.post("/api/iso8583/simulator/prepare",json=body)
        self.assertEqual(a.status_code,400);self.assertEqual(a.json()["code"],"EMV_DE55_AMOUNT_MISMATCH")
        self.assertEqual(self.sim.snapshot()["processedCount"],0)
        body["amount"]="100"
        a=await self.client.post("/api/iso8583/simulator/prepare",json=body);self.assertEqual(a.status_code,200,a.text)
        b=await self.client.post("/api/iso8583/simulator/send",json={"sessionId":self.sid,"wire":a.json()["request"]["wire"]})
        self.assertEqual(b.status_code,200,b.text);self.assertEqual(b.json()["responseCode"],"00")
        self.assertEqual(b.json()["request"]["fields"]["55"],FIXTURE)

    async def test_gateway_http(self):
        body={"sessionId":self.sid,"cardId":"DEMO-ACTIVE","nexo":payment(amount="100"),"emvData":FIXTURE}
        a=await self.client.post("/api/gateway",json=body)
        self.assertEqual(a.status_code,200,a.text)
        self.assertEqual(a.json()["iso8583"]["request"]["fields"]["55"],FIXTURE)
        b=await self.client.post("/api/gateway",json=body)
        self.assertTrue(b.json()["replayed"])
