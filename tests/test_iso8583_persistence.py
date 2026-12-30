"""Schema v2, migration, durable lifecycle/replay, transaction atomicity and real reopen."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from uuid import uuid4

import httpx
from tests import _db_env
import main
from app import __version__
from app.storage import Database, StorageError, SCHEMA_VERSION, LEGACY_TABLES, ISO8583_TABLES, APPLICATION_ID
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.services.iso8583_simulator import SimulatorError
from app.services.persistent_engines import PersistentRetailerEngine, PersistentIsoFlowEngine
from app.services.xsd_validator import XSDValidator
from app.services.iso_flow_messages import SCHEMAS
from app.retailer_models import RetailerEnvelope
from app.models import IsoRequest
from app.iso_flow_models import IsoAdvance
from tests.test_retailer import payment, reversal
from tests.test_iso_flow import batch, cmd
from app.db_backup import backup


def validator(m):
    if not XSDValidator(SCHEMAS[m["type"]]).validate_xml(m["xml"])[0]:
        raise AssertionError("invalid test document")


def legacy_rows(conn):
    return {table: [tuple(r) for r in conn.execute("SELECT * FROM "+table+" ORDER BY rowid")]
            for table in sorted(LEGACY_TABLES)}


def seeded_legacy(path):
    """Populate the unchanged v1 tables through real engines, remove v2 tables
    to reproduce the exact earlier schema and set the prior version number."""
    d=Database(path)
    r=PersistentRetailerEngine(d)
    p=r.handle(RetailerEnvelope.model_validate(payment(amount="100.00")),request_id=str(uuid4()))
    pid=p.body["SaleToPOIResponse"]["PaymentResponse"]["PaymentStatus"]["POITransactionID"]
    r.handle(RetailerEnvelope.model_validate(reversal(pid,amount="25.00")),request_id=str(uuid4()))
    i=PersistentIsoFlowEngine(d)
    f=i.submit(IsoRequest.model_validate(batch(("100.00",))),"accept",validator,request_id=str(uuid4()))["flowId"]
    i.advance(f,IsoAdvance.model_validate(cmd("dispatch")),validator,request_id=str(uuid4()))
    i.advance(f,IsoAdvance.model_validate(cmd("settle")),validator,request_id=str(uuid4()))
    with d.transaction(write=True) as conn:
        old=legacy_rows(conn)
        conn.execute("DROP TABLE gateway_operations")
        for t in ("iso8583_operations","iso8583_transactions","iso8583_cards","iso8583_session"):
            conn.execute("DROP TABLE "+t)
        conn.execute("PRAGMA user_version=1")
    return old


class PersistentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"test.db"
        self.db=Database(self.path);self.sim=PersistentISO8583Simulator(self.db)
        self.sid=self.sim.snapshot()["sessionId"]

    def p(self,mti,**kw):
        return self.sim.prepare(self.sid,mti,**kw,request_id=str(uuid4()))["request"]["wire"]

    def s(self,wire,scenario="normal",sim=None):
        return (sim or self.sim).send(self.sid,wire,scenario,request_id=str(uuid4()))

    def auth(self,amount="100"):
        return self.s(self.p("0100",card_id="DEMO-ACTIVE",amount=amount))

    def reopen(self):
        self.db=Database(self.path)
        self.sim=PersistentISO8583Simulator(self.db)
        return self.sim.snapshot()

    def test_schema_version_and_initialized_cards(self):
        self.assertEqual(SCHEMA_VERSION,5)
        d=self.db.overview()
        self.assertEqual(d["schemaVersion"],5)
        self.assertEqual(d["counts"]["iso8583_cards"],5)
        self.assertEqual(d["counts"]["iso8583_session"],1)
        self.assertEqual(d["counts"]["iso8583_operations"],0)
        self.assertEqual(self.sim.snapshot()["persistence"],"SQLITE")

    def test_prepared_reference_survives_restart(self):
        wire=self.p("0100",card_id="DEMO-ACTIVE",amount="100")
        self.assertEqual(self.reopen()["sessionId"],self.sid)
        next_wire=self.p("0100",card_id="DEMO-ACTIVE",amount="1")
        self.assertNotEqual(wire,next_wire)
        self.assertEqual(self.s(wire)["after"]["reserved"],"100.00")

    def test_hold_replay_and_original_result_survive_reopen(self):
        w=self.p("0100",card_id="DEMO-ACTIVE",amount="100")
        a=self.s(w)
        state=self.reopen()
        self.assertEqual(state["cards"][0]["reserved"],"100.00")
        self.assertEqual(state["transactions"][0]["state"],"AUTHORIZED")
        b=self.s(w)
        self.assertTrue(b["replayed"])
        self.assertEqual(a["response"],b["response"])
        self.assertEqual(a["after"],b["after"])
        self.assertEqual(b["session"]["processedCount"],1)
        self.assertEqual(self.db.overview()["counts"]["iso8583_operations"],1)

    def test_capture_refund_restart_and_replay(self):
        a=self.auth()
        self.reopen()
        capture=self.p("0200",amount="80",original_rrn=a["transaction"]["rrn"],linked_action="capture")
        b=self.s(capture)
        self.reopen()
        refund=self.p("0200",amount="25.50",original_rrn=b["transaction"]["rrn"],linked_action="refund")
        c=self.s(refund)
        state=self.reopen()
        self.assertEqual(state["cards"][0]["posted"],"445.50")
        self.assertEqual(state["cards"][0]["reserved"],"0.00")
        self.assertEqual(state["transactions"][0]["remainingRefundable"],"54.50")
        self.assertEqual(c["originalTransaction"]["state"],"PARTIALLY_REFUNDED")
        self.assertTrue(self.s(refund)["replayed"])
        self.assertTrue(self.s(capture)["replayed"])
        self.assertEqual(self.reopen()["cards"][0]["posted"],"445.50")

    def test_declined_decision_and_network_state_survive(self):
        w=self.p("0200",card_id="DEMO-LOW",amount="100")
        self.assertEqual(self.s(w)["responseCode"],"51")
        off=self.p("0800",network_code="002");self.s(off)
        state=self.reopen()
        self.assertFalse(state["networkOnline"])
        replay=self.s(w)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["responseCode"],"51")
        self.assertFalse(replay["session"]["networkOnline"])
        self.assertEqual(self.s(self.p("0100",card_id="DEMO-ACTIVE",amount="5"))["responseCode"],"91")

    def test_reversal_and_expiry_persist(self):
        a=self.auth("50")
        r=self.s(self.p("0400",original_rrn=a["transaction"]["rrn"]))
        self.assertEqual(r["originalTransaction"]["state"],"REVERSED")
        b=self.auth("20")
        self.sim.expire(self.sid,b["transaction"]["rrn"],request_id=str(uuid4()))
        state=self.reopen()
        self.assertEqual(state["cards"][0]["available"],"500.00")
        self.assertEqual({t["state"] for t in state["transactions"]},{"REVERSED","EXPIRED"})
        self.assertTrue(self.sim.expire(self.sid,b["transaction"]["rrn"])["replayed"])
        self.assertEqual(len(state["recentOperations"]),4)

    def test_saved_operation_read_does_not_mutate(self):
        a=self.auth();before=self.db.overview()["counts"]
        saved=self.sim.operation(self.sid,1)
        self.assertEqual(saved["decision"]["request"],a["request"])
        self.assertEqual(saved["decision"]["response"],a["response"])
        self.assertEqual(self.db.overview()["counts"],before)
        self.assertEqual(self.sim.snapshot()["recentOperations"][0]["revision"],1)

    def test_audit_failure_rolls_back_balance_register_and_replay(self):
        w=self.p("0100",card_id="DEMO-ACTIVE",amount="100")
        before=self.sim.snapshot();counts=self.db.overview()["counts"]
        with patch.object(self.db,"add_audit",side_effect=StorageError()):
            with self.assertRaises(StorageError):self.s(w)
        self.assertEqual(self.reopen(),before)
        self.assertEqual(self.db.overview()["counts"],counts)
        self.assertFalse(self.s(w)["replayed"])

    def test_sql_failure_rolls_back_partial_capture(self):
        a=self.auth()
        w=self.p("0200",amount="80",original_rrn=a["transaction"]["rrn"],linked_action="capture")
        before=self.sim.snapshot()
        with self.db.transaction(write=True) as conn:
            conn.execute("""CREATE TRIGGER test_fail BEFORE INSERT ON iso8583_operations
                            BEGIN SELECT RAISE(ABORT,'test'); END;""")
        try:
            with self.assertRaises(StorageError):self.s(w)
            self.assertEqual(self.reopen(),before)
        finally:
            with self.db.transaction(write=True) as conn:conn.execute("DROP TRIGGER test_fail")
        self.assertEqual(self.s(w)["responseCode"],"00")

    def test_concurrent_replays_two_independent_connections(self):
        w=self.p("0200",card_id="DEMO-ACTIVE",amount="100")
        sims=[PersistentISO8583Simulator(Database(self.path)) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            rs=list(pool.map(lambda sim:self.s(w,sim=sim),sims))
        self.assertEqual(sum(not r["replayed"] for r in rs),1)
        self.assertEqual(self.reopen()["cards"][0]["posted"],"400.00")

    def test_concurrent_distinct_refunds_no_overcredit(self):
        b=self.s(self.p("0200",card_id="DEMO-ACTIVE",amount="100"))
        rrn=b["transaction"]["rrn"]
        wires=[self.p("0200",amount="80",original_rrn=rrn,linked_action="refund") for _ in range(2)]
        sims=[PersistentISO8583Simulator(Database(self.path)) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            rs=list(pool.map(lambda pair:self.s(pair[0],sim=pair[1]),zip(wires,sims)))
        self.assertEqual(sorted(r["responseCode"] for r in rs),["00","13"])
        self.assertEqual(self.reopen()["cards"][0]["posted"],"480.00")

    def test_conflict_after_reopen(self):
        w=self.p("0200",card_id="DEMO-ACTIVE",amount="100")
        self.s(w);self.reopen()
        with self.assertRaises(SimulatorError) as err:self.s(w,"system_error")
        self.assertEqual(err.exception.code,"ISO8583_SIMULATOR_CONFLICT")

    def test_reset_erases_only_card_session_and_stales_old_reference(self):
        r=PersistentRetailerEngine(self.db)
        r.handle(RetailerEnvelope.model_validate(payment(amount="100.00")),request_id=str(uuid4()))
        w=self.p("0100",card_id="DEMO-ACTIVE",amount="100");self.s(w)
        before=self.db.overview()
        state=self.sim.reset(self.sid,request_id=str(uuid4()))
        self.assertNotEqual(state["sessionId"],self.sid)
        self.assertEqual(state["transactions"],[])
        self.assertEqual(state["cards"][0]["available"],"500.00")
        after=self.db.overview()
        self.assertEqual(before["recentNexoPayments"],after["recentNexoPayments"])
        self.assertEqual(before["accounts"],after["accounts"])
        self.assertEqual(after["counts"]["iso8583_operations"],0)
        self.assertEqual(self.reopen()["sessionId"],state["sessionId"])
        with self.assertRaises(SimulatorError):self.s(w)

    def test_backup_contains_decisions_and_original_balances(self):
        w=self.p("0100",card_id="DEMO-ACTIVE",amount="100");self.s(w)
        output=Path(self.tmp.name)/"backup.db"
        backup(self.db,output)
        b=PersistentISO8583Simulator(Database(output))
        self.assertEqual(b.snapshot(),self.sim.snapshot())
        self.assertTrue(b.send(self.sid,w)["replayed"])

    def test_in_fresh_python_process(self):
        w=self.p("0100",card_id="DEMO-ACTIVE",amount="100");self.s(w)
        code="""import json,sys
from app.storage import Database
from app.services.persistent_iso8583 import PersistentISO8583Simulator
s=PersistentISO8583Simulator(Database(sys.argv[1]))
data=s.send(sys.argv[2],sys.argv[3])
print(json.dumps({'replayed':data['replayed'],'posted':data['after']['posted'],'reserved':data['after']['reserved']}))
"""
        env=os.environ.copy();env["PYTHONPATH"]=os.pathsep.join(str(p) for p in sys.path if p)
        result=subprocess.run([sys.executable,"-c",code,str(self.path),self.sid,w],
                              env=env,capture_output=True,text=True,check=True,timeout=30)
        self.assertEqual(json.loads(result.stdout),{"replayed":True,"posted":"500.00","reserved":"100.00"})

    def test_corrupt_balance_rejected_no_reseed(self):
        self.auth()
        with self.db.transaction(write=True) as conn:conn.execute("UPDATE iso8583_cards SET reserved_minor=0 WHERE card_id='DEMO-ACTIVE'")
        with self.assertRaises(StorageError) as err:Database(self.path)
        self.assertEqual(err.exception.code,"DATABASE_INVARIANT_FAILED")
        with self.assertRaises(StorageError):self.sim.snapshot()

    def test_corrupt_replay_rejected(self):
        self.auth()
        with self.db.transaction(write=True) as conn:conn.execute("UPDATE iso8583_operations SET result_json='{}'")
        with self.assertRaises(StorageError):Database(self.path)
        with self.assertRaises(StorageError):self.sim.snapshot()

    def test_missing_session_rejected_no_reseed(self):
        with self.db.transaction(write=True) as conn:conn.execute("DELETE FROM iso8583_session")
        with self.assertRaises(StorageError):Database(self.path)
        self.assertFalse(self.db.health())

    def test_no_fallback_missing_database(self):
        self.path.unlink()
        with self.assertRaises(StorageError):self.sim.snapshot()
        with self.assertRaises(StorageError):self.sim.prepare(self.sid,"0100","DEMO-ACTIVE","100")
        self.assertFalse(self.path.exists())


class MigrationTests(unittest.TestCase):
    def test_migration_preserves_every_legacy_row(self):
        with TemporaryDirectory() as t:
            path=Path(t)/"v1.db";old=seeded_legacy(path)
            d=Database(path)
            with d.transaction() as conn:
                self.assertEqual(legacy_rows(conn),old)
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],5)
                self.assertIsNone(conn.execute("PRAGMA foreign_key_check").fetchone())
            self.assertEqual(d.overview()["counts"]["iso8583_cards"],5)
            self.assertEqual(d.overview()["counts"]["nexo_payments"],1)
            self.assertEqual(d.overview()["accounts"][0]["balance"],"900.00")
            s=PersistentISO8583Simulator(d);sid=s.snapshot()["sessionId"]
            self.assertEqual(PersistentISO8583Simulator(Database(path)).snapshot()["sessionId"],sid)

    def test_migration_failure_is_atomic(self):
        with TemporaryDirectory() as t:
            path=Path(t)/"v1.db";old=seeded_legacy(path)
            with patch("app.services.persistent_iso8583.seed_session",side_effect=StorageError()):
                with self.assertRaises(StorageError):Database(path)
            with closing(sqlite3.connect(path)) as c:
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],1)
                self.assertFalse(ISO8583_TABLES & {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")})
                self.assertEqual(legacy_rows(c),old)
            self.assertEqual(Database(path).overview()["schemaVersion"],5)

    def test_foreign_or_future_version_not_replaced(self):
        with TemporaryDirectory() as t:
            path=Path(t)/"v1.db";old=seeded_legacy(path)
            with closing(sqlite3.connect(path)) as c,c:
                c.execute("PRAGMA user_version=99")
            with self.assertRaises(StorageError) as err:Database(path)
            self.assertEqual(err.exception.code,"DATABASE_SCHEMA_UNSUPPORTED")
            with closing(sqlite3.connect(path)) as c:
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],99)
                self.assertEqual(legacy_rows(c),old)

    def test_incomplete_legacy_rejected_before_upgrade(self):
        with TemporaryDirectory() as t:
            path=Path(t)/"v1.db";seeded_legacy(path)
            with closing(sqlite3.connect(path)) as c,c:
                c.execute("DROP TABLE iso_statements")
            with self.assertRaises(StorageError):Database(path)
            with closing(sqlite3.connect(path)) as c:
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],1)
                self.assertFalse(ISO8583_TABLES & {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")})


class PersistentApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory();self.db=Database(Path(self.tmp.name)/"test.db")
        self.sim=PersistentISO8583Simulator(self.db)
        self.patches=[patch.object(main,"database",self.db),patch.object(main,"iso8583_simulator",self.sim)]
        for p in self.patches:p.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
        self.url="/api/iso8583/simulator";self.sid=self.sim.snapshot()["sessionId"]

    async def asyncTearDown(self):
        await self.client.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    async def test_saved_message_read_and_replay_over_http(self):
        p=(await self.client.post(self.url+"/prepare",json={"sessionId":self.sid,"mti":"0100","cardId":"DEMO-ACTIVE","amount":"100"})).json()
        payload={"sessionId":self.sid,"wire":p["request"]["wire"],"scenario":"normal"}
        a=await self.client.post(self.url+"/send",json=payload)
        self.assertEqual(a.status_code,200)
        saved=await self.client.get(self.url+"/operations/1",params={"sessionId":self.sid})
        self.assertEqual(saved.status_code,200,saved.text)
        self.assertEqual(saved.json()["decision"]["response"],a.json()["response"])
        b=await self.client.post(self.url+"/send",json=payload)
        self.assertTrue(b.json()["replayed"])
        self.assertEqual((await self.client.get(self.url)).json()["processedCount"],1)
        self.assertEqual(self.db.overview()["counts"]["iso8583_operations"],1)

    async def test_no_db_no_memory_fallback_and_safe_error(self):
        with patch.object(main,"database",None),patch.object(main,"iso8583_simulator",PersistentISO8583Simulator(None)):
            r=await self.client.get(self.url)
            self.assertEqual(r.status_code,503);self.assertEqual(r.json()["code"],"DATABASE_UNAVAILABLE")
            r=await self.client.post(self.url+"/prepare",json={"sessionId":self.sid,"mti":"0100","cardId":"DEMO-ACTIVE","amount":"100"})
            self.assertEqual(r.status_code,503);self.assertEqual(r.json()["code"],"DATABASE_UNAVAILABLE")

    async def test_saved_read_stale_session_not_found_and_malformed(self):
        r=await self.client.get(self.url+"/operations/1",params={"sessionId":self.sid})
        self.assertEqual(r.status_code,404)
        r=await self.client.get(self.url+"/operations/not-a-number",params={"sessionId":self.sid})
        self.assertEqual(r.status_code,400);self.assertNotIn("not-a-number",r.text)
        self.sim.reset(self.sid)
        r=await self.client.get(self.url+"/operations/1",params={"sessionId":self.sid})
        self.assertEqual(r.status_code,409)
