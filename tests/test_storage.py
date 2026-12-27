"""Contrats de durabilité et d'intégrité SQLite (bases temporaires isolées)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from tests import _db_env
import main
from app.storage import Database, StorageError
from app.services.persistent_engines import PersistentRetailerEngine, PersistentIsoFlowEngine
from app.services.retailer_engine import EngineError
from app.services.iso_flow_engine import IsoFlowError
from app.retailer_models import RetailerEnvelope
from app.models import IsoRequest
from app.iso_flow_models import IsoAdvance
from tests.test_retailer import payment, ref_request, reversal
from tests.test_iso_flow import batch, cmd

validator=main.validate_flow_document

def nexo(engine,payload,scenario="approved"):
    return engine.handle(RetailerEnvelope.model_validate(payload),scenario,request_id=str(uuid4()))

def status(outcome,category):
    return outcome.body["SaleToPOIResponse"][category+"Response"]["PaymentStatus"]

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.db"
        self.db=Database(self.path)
        self.r=PersistentRetailerEngine(self.db)
        self.i=PersistentIsoFlowEngine(self.db)
        self.addCleanup(self.tmp.cleanup)

    def start_flow(self,amounts=("100.00",),suffix="1"):
        return self.i.submit(IsoRequest.model_validate(batch(amounts,suffix)), "accept", validator)["flowId"]

    def advance(self,fid,action,aid=None,engine=None):
        return (engine or self.i).advance(fid,IsoAdvance.model_validate(cmd(action,aid)),validator,request_id=str(uuid4()))

    def test_seed_only_once(self):
        fid=self.start_flow();self.advance(fid,"dispatch");self.advance(fid,"settle")
        after=Database(self.path).overview()
        self.assertEqual([a["balance"] for a in after["accounts"]],["900.00","600.00"])
        self.assertEqual(after["counts"]["iso_ledger_entries"],2)

    def test_refund_restarts_with_same_original_and_replay(self):
        p=status(nexo(self.r,payment(amount="100.00")),"Payment")["POITransactionID"]
        data=reversal(p,amount="25.00")
        nexo(self.r,data)
        engine=PersistentRetailerEngine(Database(self.path))
        self.assertTrue(nexo(engine,data).replayed)
        self.assertEqual(status(nexo(engine,ref_request()),"TransactionStatus")["RefundedAmount"],"25.00")
        self.assertEqual(status(nexo(engine,reversal(p,"R2",amount="100.00")),"Reversal")["RefundedAmount"],"25.00")
        self.assertEqual(status(nexo(engine,reversal(p,"R3",amount="75.00")),"Reversal")["State"],"REFUNDED")

    def test_jpy_no_decimal_after_reopen(self):
        p=status(nexo(self.r,payment(currency="JPY",amount="1000")),"Payment")["POITransactionID"]
        engine=PersistentRetailerEngine(Database(self.path))
        self.assertEqual(status(nexo(engine,reversal(p,amount="123")),"Reversal")["RemainingRefundableAmount"],"877")
        self.assertEqual(Database(self.path).overview()["recentNexoPayments"][0]["refunded"],"123")

    def test_timeout_commit_survives_reopen(self):
        obj=payment()
        self.assertTrue(nexo(self.r,obj,"timeout_after_approval").timeout)
        r=PersistentRetailerEngine(Database(self.path))
        self.assertEqual(status(nexo(r,ref_request()),"TransactionStatus")["State"],"APPROVED")
        self.assertTrue(nexo(r,obj,"timeout_after_approval").replayed)
        self.assertEqual(self.db.overview()["counts"]["nexo_payments"],1)

    def test_retailer_conflict_survives_reopen(self):
        nexo(self.r,payment())
        with self.assertRaises(EngineError) as e:
            nexo(PersistentRetailerEngine(Database(self.path)),payment(amount="200.00"))
        self.assertEqual(e.exception.code,"SERVICE_ID_CONFLICT")

    def test_iso_resume_after_restart(self):
        fid=self.start_flow()
        self.advance(fid,"dispatch")
        i=PersistentIsoFlowEngine(Database(self.path))
        self.assertEqual(i.get(fid)["stage"],"DISPATCHED")
        settled=self.advance(fid,"settle",engine=i)
        again=self.advance(fid,"settle",engine=PersistentIsoFlowEngine(Database(self.path)))
        self.assertTrue(again["replayed"])
        self.assertEqual(again["messages"],settled["messages"])
        self.assertEqual(self.db.overview()["counts"]["iso_ledger_entries"],2)

    def test_saved_statement_and_xml(self):
        fid=self.start_flow();self.advance(fid,"dispatch");self.advance(fid,"settle")
        doc=self.i.statement("DEMO-A",validator)
        with Database(self.path).transaction() as c:
            r=c.execute("SELECT * FROM iso_statements").fetchone()
            self.assertEqual(r["xml"],doc["message"]["xml"])
            self.assertEqual(json.loads(r["document_json"]),doc["message"]["document"])
            self.assertEqual(r["closing_minor"],90000)

    def test_atomic_rollback_on_db_failure(self):
        fid=self.start_flow();self.advance(fid,"dispatch")
        before=self.db.overview()
        with patch.object(self.db,"add_audit",side_effect=StorageError()):
            with self.assertRaises(StorageError):
                self.advance(fid,"settle")
        after=self.db.overview()
        self.assertEqual(before["counts"],after["counts"])
        self.assertEqual(before["accounts"],after["accounts"])
        self.assertEqual(self.i.get(fid)["stage"],"DISPATCHED")

    def test_atomic_refund_rollback(self):
        p=status(nexo(self.r,payment()),"Payment")["POITransactionID"]
        with patch.object(self.db,"add_audit",side_effect=StorageError()):
            with self.assertRaises(StorageError):
                nexo(self.r,reversal(p))
        self.assertEqual(status(nexo(self.r,ref_request()),"TransactionStatus")["RefundedAmount"],"0.00")
        self.assertFalse(nexo(self.r,reversal(p)).replayed)

    def test_concurrent_refunds_independent_connections(self):
        p=status(nexo(self.r,payment(amount="100.00")),"Payment")["POITransactionID"]
        def worker(n):
            return nexo(PersistentRetailerEngine(Database(self.path)),reversal(p,"R"+str(n),amount="75.00"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(worker,range(2)))
        self.assertEqual(sum(o.body["SaleToPOIResponse"]["ReversalResponse"]["Response"]["Result"]=="Success" for o in outcomes),1)
        self.assertEqual(self.db.overview()["recentNexoPayments"][0]["refunded"],"75.00")

    def test_concurrent_settlement_no_overdraft(self):
        fs=[self.start_flow(("800.00",),str(n)) for n in range(2)]
        for fid in fs:self.advance(fid,"dispatch")
        def worker(fid):
            return self.advance(fid,"settle",engine=PersistentIsoFlowEngine(Database(self.path)))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(worker,fs))
        self.assertEqual({r["stage"] for r in results},{"SETTLED","REJECTED"})
        self.assertEqual([a["balance"] for a in self.db.overview()["accounts"]],["200.00","1300.00"])
        self.assertEqual(self.db.overview()["counts"]["iso_ledger_entries"],2)

    def test_ledger_append_only(self):
        fid=self.start_flow();self.advance(fid,"dispatch");self.advance(fid,"settle")
        with self.assertRaises(StorageError):
            with self.db.transaction(write=True) as c:
                c.execute("DELETE FROM iso_ledger_entries")
        self.assertEqual(self.db.overview()["counts"]["iso_ledger_entries"],2)

    def test_online_backup_and_no_overwrite(self):
        from app.db_backup import backup
        fid=self.start_flow();self.advance(fid,"dispatch");self.advance(fid,"settle")
        target=Path(self.tmp.name)/"snapshot.db"
        backup(self.db,target)
        self.assertEqual(Database(target).overview()["accounts"],self.db.overview()["accounts"])
        with self.assertRaises(StorageError): backup(self.db,target)
        self.assertEqual(Database(target).overview()["counts"]["iso_ledger_entries"],2)

    def test_wrong_schema_does_not_replace(self):
        path=Path(self.tmp.name)/"foreign.db"
        # Commit before closing the file handle, including on Windows.
        with closing(sqlite3.connect(path)) as c, c:
            c.execute("CREATE TABLE unrelated(x TEXT)");c.execute("INSERT INTO unrelated VALUES('keep')")
        with self.assertRaises(StorageError) as e: Database(path)
        self.assertEqual(e.exception.code,"DATABASE_SCHEMA_UNSUPPORTED")
        with closing(sqlite3.connect(path)) as c:
            self.assertEqual(c.execute("SELECT x FROM unrelated").fetchone()[0],"keep")

    def test_missing_database_no_fallback(self):
        self.path.unlink()
        self.assertFalse(self.db.health())
        with self.assertRaises(StorageError): nexo(self.r,payment())
        self.assertFalse(self.path.exists())

    def test_detect_changed_balance(self):
        with self.db.transaction(write=True) as c:
            c.execute("UPDATE iso_accounts SET balance_minor=1 WHERE account_id='DEMO-A'")
        with self.assertRaises(StorageError) as e: Database(self.path)
        self.assertEqual(e.exception.code,"DATABASE_INVARIANT_FAILED")

    def test_reopen_in_fresh_python_process(self):
        fid=self.start_flow();self.advance(fid,"dispatch")
        nexo(self.r,payment(amount="100.00"))
        code="""import json,sys
from app.storage import Database
from app.services.persistent_engines import PersistentIsoFlowEngine
from app.iso_flow_models import IsoAdvance
from app.services.xsd_validator import XSDValidator
from app.services.iso_flow_messages import SCHEMAS
d=Database(sys.argv[1])
def check(m):
    assert XSDValidator(SCHEMAS[m['type']]).validate_xml(m['xml'])[0]
result=PersistentIsoFlowEngine(d).advance(sys.argv[2],IsoAdvance.model_validate({'ActionID':'DEMO-ACT-SETTLE','Action':'settle'}),check)
print(json.dumps({'stage':result['stage'],'overview':d.overview()}))
"""
        env=os.environ.copy();env["PYTHONPATH"]=os.pathsep.join(sys.path)
        run=subprocess.run([sys.executable,"-c",code,str(self.path),fid],env=env,capture_output=True,text=True,timeout=30,check=True)
        payload=json.loads(run.stdout)
        self.assertEqual(payload["stage"],"SETTLED")
        self.assertEqual(payload["overview"]["counts"]["nexo_payments"],1)
        self.assertEqual(payload["overview"]["counts"]["iso_ledger_entries"],2)
        self.assertEqual(self.i.get(fid)["stage"],"SETTLED")

class StorageApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_health_overview_and_no_card_data(self):
        with TemporaryDirectory() as tmp:
            db=Database(Path(tmp)/"test.db")
            with patch.object(main,"database",db),patch.object(main,"retailer_engine",PersistentRetailerEngine(db)):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost") as client:
                    self.assertTrue((await client.get("/health")).json()["database"])
                    r=await client.post("/api/nexo/retailer",json=payment())
                    self.assertEqual(r.status_code,200)
                    invalid=await client.post("/api/nexo/sale",json={"cardNumber":"4111111111111111"})
                    self.assertEqual(invalid.status_code,400)
                    over=(await client.get("/api/storage/overview")).json()
                    self.assertEqual(over["counts"]["nexo_payments"],1)
                    self.assertEqual(over["counts"]["audit_events"],2)
                    self.assertNotIn("4111111111111111",json.dumps(over))
                    with db.transaction() as conn:
                        self.assertNotIn("4111111111111111","\n".join(conn.iterdump()))

    async def test_unavailable_database_is_explicit(self):
        with patch.object(main,"database",None),patch.object(main,"retailer_engine",PersistentRetailerEngine(None)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost") as client:
                self.assertEqual((await client.get("/health")).status_code,503)
                self.assertEqual((await client.get("/api/storage/overview")).json()["code"],"DATABASE_UNAVAILABLE")
                r=await client.post("/api/nexo/retailer",json=payment())
                self.assertEqual(r.status_code,503)
                self.assertEqual(r.json()["code"],"DATABASE_UNAVAILABLE")
