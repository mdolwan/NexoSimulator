"""Tests du cycle ISO 20022 fictif, règles financières et atomicité."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import unittest
from unittest.mock import patch
import httpx
from tests import _db_env
import main
from tempfile import TemporaryDirectory
from pathlib import Path
from app.storage import Database
from app.services.persistent_engines import PersistentIsoFlowEngine
from app.models import IsoRequest
from app.iso_flow_models import IsoAdvance
from app.services.iso_flow_engine import IsoFlowEngine, IsoFlowError, ACCOUNTS
from app.services.iso_flow_messages import VERSIONS

BASE="/api/iso20022/flow"
A=ACCOUNTS["DEMO-A"]; B=ACCOUNTS["DEMO-B"]

def batch(amounts=("100.00",),suffix="1",debtor=A,creditor=B,currency="EUR"):
    def account(iban): return {"Id":{"IBAN":iban}}
    total=str(sum((Decimal(str(x)) for x in amounts),Decimal(0)))
    txs=[{"PmtId":{"InstrId":f"DEMO-I-{suffix}-{i}","EndToEndId":f"DEMO-E-{suffix}-{i}"},
          "Amt":{"InstdAmt":{"@Ccy":currency,"#text":amt}},"Cdtr":{"Nm":"DEMO CLIENT B"},
          "CdtrAcct":account(creditor)} for i,amt in enumerate(amounts)]
    return {"CstmrCdtTrfInitn":{"GrpHdr":{"MsgId":"DEMO-MSG-"+suffix,
        "CreDtTm":"2026-12-27T15:00:00Z","NbOfTxs":len(txs),"CtrlSum":total,
        "InitgPty":{"Nm":"DEMO CLIENT A"}},"PmtInf":{
        "PmtInfId":"DEMO-PMT-"+suffix,"PmtMtd":"TRF","NbOfTxs":len(txs),"CtrlSum":total,
        "Dbtr":{"Nm":"DEMO CLIENT A"},"DbtrAcct":account(debtor),"CdtTrfTxInf":txs}}}

def cmd(action,aid=None):
    return {"ActionID":aid or "DEMO-ACT-"+action.upper(),"Action":action}

class IsoFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory()
        self.db=Database(Path(self.tmp.name)/"test.db")
        self.engine=PersistentIsoFlowEngine(self.db)
        self.db_patch=patch.object(main,"database",self.db); self.db_patch.start()
        self.patch=patch.object(main,"iso_flow_engine",self.engine);self.patch.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
    async def asyncTearDown(self):
        await self.client.aclose();self.patch.stop();self.db_patch.stop();self.tmp.cleanup()
    async def submit(self,payload=None,scenario="accept",status=200):
        r=await self.client.post(BASE+"/pain001",params={"scenario":scenario},json=batch() if payload is None else payload)
        self.assertEqual(r.status_code,status,r.text)
        return r.json()
    async def advance(self,fid,action,aid=None,status=200):
        r=await self.client.post(BASE+"/"+fid+"/advance",json=cmd(action,aid))
        self.assertEqual(r.status_code,status,r.text);return r.json()
    async def statement(self,account="DEMO-A"):
        r=await self.client.get(BASE+"/statements/"+account);self.assertEqual(r.status_code,200,r.text);return r.json()
    async def dispatched(self,amounts=("100.00",)):
        initial=await self.submit(batch(amounts))
        return await self.advance(initial["flowId"],"dispatch")
    async def test_initial_accept_no_booking(self):
        r=await self.submit()
        self.assertEqual(r["stage"],"ACCEPTED");self.assertEqual(r["summary"]["settledAmount"],"0.00")
        self.assertEqual([x["type"] for x in r["messages"]],["pain.001","pain.002"])
        self.assertEqual((await self.statement())["closingBalance"],"1000.00")
    async def test_initial_rejection_no_interbank(self):
        r=await self.submit(scenario="reject_at_bank")
        self.assertEqual(r["stage"],"REJECTED")
        self.assertEqual(r["summary"]["rejectedAmount"],"100.00")
        self.assertEqual(len(r["messages"]),2)
        err=await self.advance(r["flowId"],"dispatch",status=409)
        self.assertEqual(err["code"],"ISO_INVALID_TRANSITION")
    async def test_dispatch_generates_messages_no_booking(self):
        d=await self.dispatched()
        self.assertEqual(d["stage"],"DISPATCHED")
        self.assertEqual([m["type"] for m in d["messages"]],["pain.001","pain.002","pacs.008","pacs.002","pain.002"])
        self.assertEqual(d["transfers"][0]["status"],"PDNG")
        self.assertEqual((await self.statement())["entryCount"],0)
    async def test_complete_settlement_balances_and_notifications(self):
        d=await self.dispatched();r=await self.advance(d["flowId"],"settle")
        self.assertEqual(r["stage"],"SETTLED")
        self.assertEqual(r["summary"]["settledAmount"],"100.00")
        self.assertEqual(r["messages"][-1]["type"],"camt.054")
        a,b=await self.statement(),await self.statement("DEMO-B")
        self.assertEqual((a["closingBalance"],b["closingBalance"]),("900.00","600.00"))
        self.assertEqual((a["totalDebits"],b["totalCredits"]),("100.00","100.00"))
        self.assertEqual(a["message"]["type"],"camt.053")
        for document in r["messages"]+[a["message"],b["message"]]:
            self.assertTrue(main.iso_flow_validators[document["type"]].validate_xml(document["xml"])[0])
    async def test_interbank_rejection_no_booking(self):
        d=await self.dispatched();r=await self.advance(d["flowId"],"reject")
        self.assertEqual(r["stage"],"REJECTED");self.assertEqual(r["summary"]["rejectedAmount"],"100.00")
        self.assertNotIn("camt.054",[m["type"] for m in r["messages"]])
        self.assertEqual((await self.statement())["entryCount"],0)
    async def test_partial_settlement(self):
        d=await self.dispatched(("100.00","50.00"));r=await self.advance(d["flowId"],"partial")
        self.assertEqual(r["stage"],"PARTIAL");self.assertEqual(r["summary"]["requestedAmount"],"150.00")
        self.assertEqual(r["summary"]["settledAmount"],"100.00");self.assertEqual(r["summary"]["rejectedAmount"],"50.00")
        self.assertEqual([x["status"] for x in r["transfers"]],["ACSC","RJCT"])
        self.assertEqual((await self.statement())["entryCount"],1)
    async def test_group_level_partial_status(self):
        d=await self.dispatched(("100.00","50.00"));r=await self.advance(d["flowId"],"partial")
        p=[m for m in r["messages"] if m["type"]=="pacs.002"][-1]
        self.assertEqual(p["document"]["FIToFIPmtStsRpt"]["OrgnlGrpInfAndSts"]["GrpSts"],"PART")
    async def test_single_partial_not_allowed(self):
        d=await self.dispatched();e=await self.advance(d["flowId"],"partial",status=409)
        self.assertEqual(e["code"],"ISO_PARTIAL_REQUIRES_MULTIPLE")
    async def test_insufficient_funds(self):
        d=await self.dispatched(("1200.00",));r=await self.advance(d["flowId"],"settle")
        self.assertEqual(r["stage"],"REJECTED");self.assertEqual(r["transfers"][0]["reason"],"AM04")
        self.assertEqual((await self.statement())["closingBalance"],"1000.00")
    async def test_mixed_funds(self):
        d=await self.dispatched(("900.00","200.00"));r=await self.advance(d["flowId"],"settle")
        self.assertEqual(r["stage"],"PARTIAL");self.assertEqual(r["summary"]["settledAmount"],"900.00")
        self.assertEqual(r["transfers"][1]["reason"],"AM04")
        self.assertEqual((await self.statement())["closingBalance"],"100.00")
    async def test_submit_replay(self):
        a,b=await self.submit(),await self.submit()
        self.assertTrue(b["replayed"]);self.assertEqual(a["flowId"],b["flowId"])
        self.assertEqual(self.db.overview()["counts"]["iso_flows"],1)
    async def test_submit_numeric_equivalence(self):
        a=await self.submit();b=await self.submit(batch((100,)))
        self.assertEqual(a["flowId"],b["flowId"]);self.assertTrue(b["replayed"])
    async def test_submit_changed_payload_conflict(self):
        await self.submit();r=await self.submit(batch(("101",)),status=409)
        self.assertEqual(r["code"],"ISO_MESSAGE_ID_CONFLICT")
    async def test_submit_changed_scenario_conflict(self):
        await self.submit();r=await self.submit(scenario="reject_at_bank",status=409)
        self.assertEqual(r["code"],"ISO_MESSAGE_ID_CONFLICT")
    async def test_end_to_end_conflict(self):
        a=batch();await self.submit(a)
        a["CstmrCdtTrfInitn"]["GrpHdr"]["MsgId"]="DEMO-NEW"
        self.assertEqual((await self.submit(a,status=409))["code"],"ISO_END_TO_END_CONFLICT")
    async def test_action_replay_no_double_booking(self):
        d=await self.dispatched();fid=d["flowId"]
        a=await self.advance(fid,"settle");b=await self.advance(fid,"settle")
        self.assertTrue(b["replayed"]);self.assertEqual(a["messages"],b["messages"])
        self.assertEqual((await self.statement())["entryCount"],1)
    async def test_same_action_id_different_action(self):
        d=await self.dispatched();r=await self.advance(d["flowId"],"reject","DEMO-ACT-DISPATCH",409)
        self.assertEqual(r["code"],"ISO_ACTION_ID_CONFLICT")
    async def test_new_action_cannot_settle_twice(self):
        d=await self.dispatched();await self.advance(d["flowId"],"settle")
        r=await self.advance(d["flowId"],"settle","DEMO-ACT-NEW",409)
        self.assertEqual(r["code"],"ISO_INVALID_TRANSITION")
        self.assertEqual((await self.statement())["entryCount"],1)
    async def test_settle_before_dispatch_invalid(self):
        d=await self.submit();r=await self.advance(d["flowId"],"settle",status=409)
        self.assertEqual(r["code"],"ISO_INVALID_TRANSITION")
    async def test_unknown_flow(self):
        r=await self.client.get(BASE+"/FLOW-"+"0"*32)
        self.assertEqual(r.status_code,404)
    async def test_unknown_account(self):
        r=await self.client.get(BASE+"/statements/INVALID")
        self.assertEqual(r.status_code,404)
    async def test_invalid_scenario(self):
        self.assertEqual((await self.submit(scenario="wrong",status=400))["code"],"INVALID_SCENARIO")
    async def test_invalid_account_rejected(self):
        r=await self.submit(batch(creditor="FR0000000000000000000000000"),status=400)
        self.assertEqual(r["code"],"DEMO_IBAN_ONLY")
    async def test_same_account(self):
        r=await self.submit(batch(creditor=A),status=400);self.assertEqual(r["code"],"ISO_SAME_ACCOUNT")
    async def test_unsupported_iso_currency(self):
        r=await self.submit(batch(currency="USD"),status=400);self.assertEqual(r["code"],"ISO_EUR_ONLY")
    async def test_non_demo_name(self):
        a=batch();a["CstmrCdtTrfInitn"]["GrpHdr"]["InitgPty"]["Nm"]="NONDEMO"
        self.assertEqual((await self.submit(a,status=400))["code"],"ISO_DEMO_IDENTIFIERS_ONLY")
    async def test_count_mismatch(self):
        a=batch();a["CstmrCdtTrfInitn"]["GrpHdr"]["NbOfTxs"]=2
        self.assertEqual((await self.submit(a,status=400))["code"],"TRANSACTION_COUNT_MISMATCH")
    async def test_sum_mismatch(self):
        a=batch();a["CstmrCdtTrfInitn"]["GrpHdr"]["CtrlSum"]="50"
        self.assertEqual((await self.submit(a,status=400))["code"],"CONTROL_SUM_MISMATCH")
    async def test_duplicate_instruction(self):
        a=batch(("100","50"));tx=a["CstmrCdtTrfInitn"]["PmtInf"]["CdtTrfTxInf"]
        tx[1]["PmtId"]["InstrId"]=tx[0]["PmtId"]["InstrId"]
        self.assertEqual((await self.submit(a,status=400))["code"],"ISO_DUPLICATE_INSTRUCTION")
    async def test_precision(self):
        self.assertEqual((await self.submit(batch(("1.001",)),status=400))["code"],"INVALID_AMOUNT_PRECISION")
    async def test_negative_amount(self):
        self.assertEqual((await self.submit(batch(("-100",)),status=400))["code"],"NON_POSITIVE_AMOUNT")
    async def test_batch_limit(self):
        self.assertEqual((await self.submit(batch(("1",)*51),status=400))["code"],"ISO_BATCH_LIMIT")
    async def test_flow_capacity(self):
        self.engine.max_flows=1;await self.submit()
        self.assertEqual((await self.submit(batch(suffix="2"),status=503))["code"],"ISO_CAPACITY_REACHED")
    async def test_missing_xsd_fails_closed(self):
        with patch.dict(main.iso_flow_validators,{"pacs.008":None}):
            self.assertEqual((await self.submit(status=503))["code"],"SCHEMA_UNAVAILABLE")
            self.assertEqual((await self.client.get("/health")).status_code,503)
        self.assertEqual(self.db.overview()["counts"]["iso_flows"],0)
    async def test_generated_xsd_failure_rolls_back(self):
        d=await self.dispatched()
        class Rejecting:
            def validate_xml(self,xml):return False,"XSD_VALIDATION_FAILED"
        with patch.dict(main.iso_flow_validators,{"camt.054":Rejecting()}):
            r=await self.advance(d["flowId"],"settle",status=500)
            self.assertEqual(r["code"],"ISO_DOCUMENT_VALIDATION_FAILED")
        self.assertEqual((await self.statement())["entryCount"],0)
        current=(await self.client.get(BASE+"/"+d["flowId"])).json()
        self.assertEqual(current["stage"],"DISPATCHED")
        self.assertEqual((await self.advance(d["flowId"],"settle"))["stage"],"SETTLED")
    async def test_xsd_namespace_private(self):
        d=await self.dispatched();r=await self.advance(d["flowId"],"settle")
        for doc in r["messages"]:
            self.assertIn("urn:nexosimulator:demo:iso20022:"+VERSIONS[doc["type"]],doc["xml"])
            self.assertEqual(doc["profile"],"DEMO_PRIVATE")
    async def test_statement_reconciles(self):
        d=await self.dispatched(("40.00","60.00"));await self.advance(d["flowId"],"settle")
        for account in ("DEMO-A","DEMO-B"):
            r=await self.statement(account)
            self.assertEqual(Decimal(r["openingBalance"])+Decimal(r["totalCredits"])-Decimal(r["totalDebits"]),
                             Decimal(r["closingBalance"]))
    async def test_get_current_replay_observes_current(self):
        d=await self.dispatched();await self.advance(d["flowId"],"settle")
        r=await self.submit();self.assertTrue(r["replayed"]);self.assertEqual(r["stage"],"SETTLED")
    async def test_interbank_references_are_linked(self):
        d=await self.dispatched()
        r=await self.advance(d["flowId"],"settle")
        outbound=next(m for m in r["messages"] if m["type"]=="pacs.008")
        original=outbound["document"]["FIToFICstmrCdtTrf"]["CdtTrfTxInf"][0]["PmtId"]
        final=[m for m in r["messages"] if m["type"]=="pacs.002"][-1]
        status=final["document"]["FIToFIPmtStsRpt"]
        self.assertEqual(status["OrgnlGrpInfAndSts"]["OrgnlMsgId"],outbound["messageId"])
        tx=status["TxInfAndSts"][0]
        self.assertEqual((tx["OrgnlEndToEndId"],tx["OrgnlTxId"],tx["OrgnlUETR"]),
                         (original["EndToEndId"],original["TxId"],original["UETR"]))
        stmt=(await self.statement())["message"]["document"]["BkToCstmrStmt"]["Stmt"]
        self.assertEqual(stmt["Ntry"][0]["NtryDtls"]["TxDtls"]["Refs"]["UETR"],original["UETR"])
    async def test_multiple_blocks(self):
        p=batch(("100","50"));g=p["CstmrCdtTrfInitn"];a=g["PmtInf"];b=deepcopy(a)
        a.update(NbOfTxs=1,CtrlSum="100",CdtTrfTxInf=[a["CdtTrfTxInf"][0]])
        b.update(PmtInfId="DEMO-PMT-2",NbOfTxs=1,CtrlSum="50",CdtTrfTxInf=[b["CdtTrfTxInf"][1]])
        g["PmtInf"]=[a,b]
        r=await self.submit(p);d=await self.advance(r["flowId"],"dispatch")
        r=await self.advance(d["flowId"],"settle")
        self.assertEqual(r["summary"]["settledAmount"],"150.00")
        self.assertEqual((await self.statement())["entryCount"],2)
    async def test_reverse_direction_reconciliation(self):
        r=await self.submit(batch(("50",),debtor=B,creditor=A))
        await self.advance(r["flowId"],"dispatch")
        await self.advance(r["flowId"],"settle")
        a,b=await self.statement(),await self.statement("DEMO-B")
        self.assertEqual((a["closingBalance"],b["closingBalance"]),("1050.00","450.00"))
        self.assertEqual(Decimal(a["closingBalance"])+Decimal(b["closingBalance"]),Decimal("1500.00"))
    async def test_openapi_and_assets(self):
        r=await self.client.get("/openapi.json")
        self.assertIn("requestBody",r.json()["paths"][BASE+"/pain001"]["post"])
        self.assertEqual((await self.client.get("/static/iso_flow.js")).status_code,200)
        self.assertIn("flow-content",(await self.client.get("/")).text)

class IsoFlowConcurrencyTests(unittest.TestCase):
    def validate(self,doc): main.validate_flow_document(doc)
    def test_concurrent_settlement_no_overdraft(self):
        engine=IsoFlowEngine()
        flows=[]
        for i in ("1","2"):
            f=engine.submit(IsoRequest.model_validate(batch(("700",),suffix=i)),"accept",self.validate)
            engine.advance(f["flowId"],IsoAdvance.model_validate(cmd("dispatch")),self.validate)
            flows.append(f["flowId"])
        def settle(fid):
            return engine.advance(fid,IsoAdvance.model_validate(cmd("settle")),self.validate)
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(settle,flows))
        self.assertEqual(sorted(r["stage"] for r in result),["REJECTED","SETTLED"])
        self.assertEqual(engine.statement("DEMO-A",self.validate)["closingBalance"],"300.00")
        self.assertEqual(engine.statement("DEMO-B",self.validate)["closingBalance"],"1200.00")
    def test_concurrent_replay(self):
        engine=IsoFlowEngine()
        payload=IsoRequest.model_validate(batch())
        with ThreadPoolExecutor(max_workers=4) as pool:
            rs=list(pool.map(lambda _:engine.submit(payload,"accept",self.validate),range(8)))
        self.assertEqual(len({r["flowId"] for r in rs}),1)
        self.assertEqual(sum(not r["replayed"] for r in rs),1)
