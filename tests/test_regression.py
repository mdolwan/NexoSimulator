"""Tests de régression utilisables sans réseau ni données réelles."""
import copy
import io
import json
import logging
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from decimal import Decimal
import httpx
from tests import _db_env
import main
from app.services.converter import json_to_xml
from app.services.audit_logger import logger, mask_pan
from app.services.xsd_validator import XSDValidator

N = "/api/nexo/sale"
I = "/api/iso20022/pain001"
HTML = (main.BASE / "templates" / "index.html").read_text(encoding="utf-8")
def fixture(label):
    return json.loads(re.search(f'<textarea id="{label}-json">(.*?)</textarea>', HTML, re.S).group(1))
def change(obj, path, value=None, delete=False):
    for key in path[:-1]:
        obj = obj[key]
    if delete:
        del obj[path[-1]]
    else:
        obj[path[-1]] = value
def path_n(*parts):
    return ("saleRequest","paymentTransaction",*parts)
def case(label, url, path, value, code, delete=False):
    return (label, url, path, value, code, delete)

CASES = [
    case("nexo_missing_currency", N, path_n("amountsReq","currency"), None, "INVALID_REQUEST", True),
    case("nexo_missing_cvv", N, path_n("paymentData","cardVerificationValue"), None, "INVALID_REQUEST", True),
    case("nexo_negative", N, path_n("amountsReq","requestedAmount"), -25, "NON_POSITIVE_AMOUNT"),
    case("nexo_zero", N, path_n("amountsReq","requestedAmount"), 0, "NON_POSITIVE_AMOUNT"),
    case("nexo_currency_format", N, path_n("amountsReq","currency"), "INVALID", "INVALID_REQUEST"),
    case("nexo_currency_unsupported", N, path_n("amountsReq","currency"), "ZZZ", "UNSUPPORTED_CURRENCY"),
    case("nexo_timestamp", N, ("messageHeader","timestamp"), "not-a-date", "INVALID_REQUEST"),
    case("nexo_type", N, ("messageHeader","messageType"), "Unrelated", "INVALID_REQUEST"),
    case("nexo_card_letters", N, path_n("paymentData","cardNumber"), "INVALID", "INVALID_REQUEST"),
    case("nexo_card_not_demo", N, path_n("paymentData","cardNumber"), "0000000000000000", "DEMO_CARD_ONLY"),
    case("nexo_expiry", N, path_n("paymentData","expiryDate"), "99/99", "INVALID_REQUEST"),
    case("nexo_cvv", N, path_n("paymentData","cardVerificationValue"), "abc", "INVALID_REQUEST"),
    case("nexo_precision", N, path_n("amountsReq","requestedAmount"), "10.001", "INVALID_AMOUNT_PRECISION"),
    case("nexo_bool_amount",N,path_n("amountsReq","requestedAmount"),True,"INVALID_REQUEST"),
    case("nexo_invalid_decimal",N,path_n("amountsReq","requestedAmount"),"SYNTHETIC_MARKER","INVALID_REQUEST"),
    case("iso_bad_count", I, ("CstmrCdtTrfInitn","GrpHdr","NbOfTxs"), 99, "TRANSACTION_COUNT_MISMATCH"),
    case("iso_bad_block_count", I, ("CstmrCdtTrfInitn","PmtInf","NbOfTxs"), 2, "TRANSACTION_COUNT_MISMATCH"),
    case("iso_bad_sum", I, ("CstmrCdtTrfInitn","GrpHdr","CtrlSum"), "999.00", "CONTROL_SUM_MISMATCH"),
    case("iso_bad_block_sum", I, ("CstmrCdtTrfInitn","PmtInf","CtrlSum"), "99.00", "CONTROL_SUM_MISMATCH"),
    case("iso_negative", I, ("CstmrCdtTrfInitn","PmtInf","CdtTrfTxInf","Amt","InstdAmt","#text"), "-100", "NON_POSITIVE_AMOUNT"),
    case("iso_date", I, ("CstmrCdtTrfInitn","GrpHdr","CreDtTm"), "bad-date", "INVALID_REQUEST"),
    case("iso_method", I, ("CstmrCdtTrfInitn","PmtInf","PmtMtd"), "other", "INVALID_REQUEST"),
    case("iso_iban_not_demo",I,("CstmrCdtTrfInitn","PmtInf","DbtrAcct","Id","IBAN"),"FR0000000000000000000000000","DEMO_IBAN_ONLY"),
    case("iso_missing_block", I, ("CstmrCdtTrfInitn","PmtInf"), None, "INVALID_REQUEST", True),
]

class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://localhost")
    async def asyncTearDown(self):
        await self.client.aclose()
    async def send(self,url,obj,status=200,code=None):
        res=await self.client.post(url,json=obj)
        self.assertEqual(res.status_code,status,res.text)
        if code:
            self.assertEqual(res.json()["code"],code)
        return res
    async def test_nexo_baseline(self):
        res=await self.send(N,fixture("nexo"))
        self.assertTrue(res.json()["simulation"])
        self.assertEqual(res.json()["saleResponse"]["response"]["Result"],"Success")
    async def test_iso_baseline(self):
        res=await self.send(I,fixture("iso"))
        self.assertTrue(res.json()["simulation"])
    async def test_optional_payment_data(self):
        obj=fixture("nexo"); change(obj,path_n("paymentData"),delete=True)
        await self.send(N,obj)
    async def test_reordered_json(self):
        obj=fixture("nexo"); obj=dict(reversed(list(obj.items())))
        obj["messageHeader"]=dict(reversed(list(obj["messageHeader"].items())))
        await self.send(N,obj)
    async def test_two_transfers(self):
        obj=fixture("iso"); group=obj["CstmrCdtTrfInitn"]
        p=group["PmtInf"]; second=copy.deepcopy(p["CdtTrfTxInf"])
        second["PmtId"]["EndToEndId"]="E2E-02"
        p["CdtTrfTxInf"]=[p["CdtTrfTxInf"],second]
        for x in (p,group["GrpHdr"]):
            x.update(NbOfTxs=2,CtrlSum="200.00")
        await self.send(I,obj)
    async def test_two_payment_blocks(self):
        obj=fixture("iso"); grp=obj["CstmrCdtTrfInitn"]; p=grp["PmtInf"]
        second=copy.deepcopy(p); second["PmtInfId"]="PMT-02"
        second["CdtTrfTxInf"]["PmtId"]["EndToEndId"]="E2E-02"
        grp["PmtInf"]=[p,second]; grp["GrpHdr"].update(NbOfTxs=2,CtrlSum="200.00")
        await self.send(I,obj)
    async def test_inconsistent_multi_transfer_count(self):
        obj=fixture("iso"); p=obj["CstmrCdtTrfInitn"]["PmtInf"]
        p["CdtTrfTxInf"]=[p["CdtTrfTxInf"],copy.deepcopy(p["CdtTrfTxInf"])]
        await self.send(I,obj,400,"TRANSACTION_COUNT_MISMATCH")
    async def test_malformed_json(self):
        for url in (N,I):
            with self.subTest(url=url):
                res=await self.client.post(url,content=b"{ broken",headers={"Content-Type":"application/json"})
                self.assertEqual(res.status_code,400); self.assertEqual(res.json()["code"],"INVALID_JSON")
    async def test_root_array(self):
        for url in (N,I):
            await self.send(url,[],400,"INVALID_REQUEST")
    async def test_empty_object(self):
        for url in (N,I):
            await self.send(url,{},400,"INVALID_REQUEST")
    async def test_missing_nexo_validator(self):
        with patch.object(main,"nexo_validator",None):
            await self.send(N,{},503,"SCHEMA_UNAVAILABLE")
            self.assertEqual((await self.client.get("/health")).status_code,503)
            self.assertIn("Service de validation indisponible",(await self.client.get("/")).text)
            await self.send(I,fixture("iso"))
    async def test_missing_iso_validator(self):
        with patch.object(main,"iso_validator",None):
            await self.send(I,{},503,"SCHEMA_UNAVAILABLE")
            await self.send(N,fixture("nexo"))
    async def test_mime_type(self):
        res=await self.client.post(N,content="{}",headers={"Content-Type":"text/plain"})
        self.assertEqual(res.status_code,415)
    async def test_body_limit(self):
        res=await self.client.post(N,content=b" "*(main.MAX_BODY_BYTES+1),headers={"Content-Type":"application/json"})
        self.assertEqual(res.status_code,413)
    async def test_duplicate_json_keys(self):
        res=await self.client.post(N,content='{"foo":1,"foo":2}',headers={"Content-Type":"application/json"})
        self.assertEqual(res.json()["code"],"INVALID_JSON")
        self.assertEqual(res.status_code,400)
    async def test_nan_rejected(self):
        res=await self.client.post(N,content='{"a":NaN}',headers={"Content-Type":"application/json"})
        self.assertEqual(res.json()["code"],"INVALID_JSON")
    async def test_privacy_in_errors_and_logs(self):
        obj=fixture("nexo"); marker="SYNTHETIC_PRIVATE_MARKER"
        change(obj,path_n("amountsReq","requestedAmount"),marker)
        obj[marker]="secret"
        stream=io.StringIO(); handler=logging.StreamHandler(stream); logger.addHandler(handler)
        try:
            res=await self.send(N,obj,400)
            self.assertNotIn(marker,res.text)
            self.assertNotIn(marker,stream.getvalue())
            await self.send(N,fixture("nexo"))
            self.assertNotIn("4111111111111111",stream.getvalue())
            self.assertNotIn("TXN-TEST-001",stream.getvalue())
        finally:
            logger.removeHandler(handler)
    async def test_xsd_validation_really_executed(self):
        class RejectingSchema:
            def validate_xml(self,xml): return False,"XSD_VALIDATION_FAILED"
        with patch.object(main,"nexo_validator",RejectingSchema()):
            await self.send(N,fixture("nexo"),400,"XSD_VALIDATION_FAILED")
    async def test_health_and_openapi(self):
        self.assertEqual((await self.client.get("/health")).status_code,200)
        schema=(await self.client.get("/openapi.json")).json()
        for url in (N,I):
            self.assertIn("requestBody",schema["paths"][url]["post"])
        self.assertIn("NexoRequest",schema["components"]["schemas"])
        self.assertEqual((await self.client.get("/docs")).status_code,200)
    async def test_unexpected_error_is_generic(self):
        with patch.object(main,"json_to_xml",side_effect=RuntimeError("SYNTHETIC_SECRET")):
            res=await self.send(N,fixture("nexo"),500,"INTERNAL_ERROR")
            self.assertNotIn("SYNTHETIC_SECRET",res.text)

def make_case(c):
    label,url,path,value,code,delete=c
    async def run(self):
        obj=fixture("nexo" if url==N else "iso")
        change(obj,path,value,delete)
        await self.send(url,obj,400,code)
    return run
for c in CASES:
    setattr(ApiTests,"test_"+c[0],make_case(c))

class ServiceTests(unittest.TestCase):
    def test_converter_zero_and_false(self):
        xml=json_to_xml({"zero":{"#text":0},"flag":{"#text":False},"v":True})
        self.assertIn("<zero>0</zero>",xml)
        self.assertIn("<flag>false</flag>",xml)
        self.assertIn("<v>true</v>",xml)
    def test_converter_decimal_and_attributes(self):
        xml=json_to_xml({"InstdAmt":{"@Ccy":"EUR","#text":Decimal("0.0001")}})
        self.assertIn('<InstdAmt Ccy="EUR">0.0001</InstdAmt>',xml)
    def test_converter_xml_escaping(self):
        self.assertIn("A&lt;B&amp;C",json_to_xml({"x":"A<B&C"}))
    def test_converter_invalid_xml_name(self):
        with self.assertRaises(ValueError): json_to_xml({"a>bad":"x"})
    def test_converter_null(self):
        with self.assertRaises(ValueError): json_to_xml({"x":None})
    def test_reject_dtd(self):
        v=XSDValidator("nexo_schema.xsd")
        self.assertEqual(v.validate_xml('<!DOCTYPE SaleRequest [<!ENTITY x "test">]><SaleRequest>&x;</SaleRequest>'),(False,"DTD_NOT_ALLOWED"))
    def test_schema_not_found_and_invalid(self):
        with tempfile.TemporaryDirectory() as tmp, patch("app.services.xsd_validator.XSD_BASE_PATH",Path(tmp)):
            self.assertIsNone(main.load_validator("missing.xsd"))
            (Path(tmp)/"invalid.xsd").write_text("not XML")
            self.assertIsNone(main.load_validator("invalid.xsd"))
    def test_mask_is_not_full_pan(self):
        self.assertEqual(mask_pan("1234567890"),"INVALID_PAN")
        self.assertEqual(mask_pan("4111111111111111"),"************1111")
