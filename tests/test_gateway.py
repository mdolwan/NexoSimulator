"""Bridge conversion, financial atomicity, replays, migration and HTTP contract."""
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4
import sqlite3
import unittest

import httpx
from tests import _db_env
import main
from tests.test_retailer import payment, reversal, ref_request
from app.gateway_models import GatewayRequest
from app.services.gateway import Gateway, GatewayError
from app.services.iso8583_simulator import SimulatorError
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.services.persistent_engines import PersistentRetailerEngine
from app.retailer_models import RetailerEnvelope
from app.storage import Database, StorageError, V2_TABLES, GATEWAY_TABLES


def payload(sid,body,card=None,scenario="normal"):
    return GatewayRequest.model_validate({"sessionId":sid,"nexo":body,"cardId":card,"scenario":scenario})


def response(d,category="Payment"):
    return d["nexoResponse"]["SaleToPOIResponse"][category+"Response"]


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"test.db";self.db=Database(self.path)
        self.g=Gateway(self.db);self.sim=PersistentISO8583Simulator(self.db)
        self.sid=self.g.snapshot()["sessionId"]

    def p(self,amount="100",card="DEMO-ACTIVE",scenario="normal",service="P1",txn="TX-1",currency="EUR",sale="DEMO-SALE"):
        return payload(self.sid,payment(service,txn,amount,currency,sale=sale),card,scenario)

    def send(self,p):
        return self.g.send(p,str(uuid4()))

    def refund(self,d,amount="25",service="R1",scenario="normal",sale="DEMO-SALE"):
        return payload(self.sid,reversal(d["correlation"]["poiTransactionId"],service,amount=amount,sale=sale),scenario=scenario)

    def test_payment_maps_eur_to_minor_and_0200_0210(self):
        d=self.send(self.p("25.50"));iso=d["iso8583"]
        self.assertEqual((iso["request"]["mti"],iso["response"]["mti"]),("0200","0210"))
        self.assertEqual(iso["request"]["fields"]["4"],"000000002550")
        self.assertEqual(iso["request"]["fields"]["49"],"978")
        self.assertEqual(iso["responseCode"],"00")
        self.assertEqual(response(d)["Response"]["Result"],"Success")
        self.assertEqual(d["correlation"]["rrn"],iso["request"]["fields"]["37"])
        self.assertEqual(d["correlation"]["stan"],iso["request"]["fields"]["11"])
        self.assertEqual(iso["after"]["posted"],"474.50")
        self.assertEqual(iso["after"]["reserved"],"0.00")
        self.assertEqual(self.sim.snapshot()["processedCount"],1)
        self.assertEqual(self.db.overview()["counts"]["nexo_payments"],0)

    def test_payment_refund_replay_and_reopen(self):
        p=self.p();d=self.send(p)
        r=self.refund(d);b=self.send(r)
        self.assertEqual(b["iso8583"]["request"]["fields"]["3"],"200000")
        self.assertEqual(b["iso8583"]["request"]["fields"]["90"],d["iso8583"]["transaction"]["originalData"])
        self.assertEqual(b["iso8583"]["after"]["posted"],"425.00")
        self.assertEqual(response(b,"Reversal")["PaymentStatus"]["RemainingRefundableAmount"],"75.00")
        self.g=Gateway(Database(self.path))
        a=self.send(p);c=self.send(r)
        self.assertTrue(a["replayed"] and c["replayed"])
        self.assertEqual(a["iso8583"],d["iso8583"])
        self.assertEqual(c["nexoResponse"],b["nexoResponse"])
        self.assertEqual(self.g.snapshot()["operationCount"],2)
        self.assertEqual(self.g.snapshot()["cards"][0]["posted"],"425.00")

    def test_more_than_refundable_declines_no_credit(self):
        a=self.send(self.p("25.50"));b=self.send(self.refund(a,"100"))
        self.assertEqual(b["iso8583"]["responseCode"],"13")
        self.assertEqual(response(b,"Reversal")["Response"]["Result"],"Failure")
        self.assertEqual(response(b,"Reversal")["PaymentStatus"]["RemainingRefundableAmount"],"25.50")
        self.assertEqual(b["iso8583"]["after"]["posted"],"474.50")
        self.assertEqual(self.send(self.refund(a,"25.50","R2"))["iso8583"]["after"]["posted"],"500.00")

    def test_cancel_maps_0400_0410(self):
        a=self.send(self.p())
        b=self.send(payload(self.sid,reversal(a["correlation"]["poiTransactionId"],reason="MerchantCancel",amount=None)))
        self.assertEqual((b["iso8583"]["request"]["mti"],b["iso8583"]["response"]["mti"]),("0400","0410"))
        self.assertEqual(response(b,"Reversal")["PaymentStatus"]["State"],"REVERSED")
        self.assertEqual(b["iso8583"]["after"]["posted"],"500.00")

    def test_cancel_after_refund_declines(self):
        a=self.send(self.p());self.send(self.refund(a))
        b=self.send(payload(self.sid,reversal(a["correlation"]["poiTransactionId"],service="C1",reason="MerchantCancel",amount=None)))
        self.assertEqual(b["iso8583"]["responseCode"],"12")
        self.assertEqual(b["iso8583"]["after"]["posted"],"425.00")

    def test_declined_cards_and_scenarios(self):
        cases=[("DEMO-LOW","normal","51"),("DEMO-BLOCKED","normal","05"),("DEMO-EXPIRED","normal","54"),
               ("DEMO-UNKNOWN","normal","14"),("DEMO-ACTIVE","general_decline","05"),("DEMO-ACTIVE","issuer_unavailable","91"),("DEMO-ACTIVE","system_error","96"),("DEMO-ACTIVE","insufficient_funds","51")]
        for i,(card,scenario,code) in enumerate(cases):
            with self.subTest(card=card,scenario=scenario):
                b=self.send(self.p(card=card,scenario=scenario,service="P"+str(i),txn="TX-"+str(i)))
                self.assertEqual(b["iso8583"]["responseCode"],code)
                self.assertEqual(response(b)["Response"]["Result"],"Failure")
                self.assertEqual(b["iso8583"]["before"],b["iso8583"]["after"])
        self.assertEqual(self.db.overview()["counts"]["iso8583_transactions"],0)

    def test_insufficient_funds_rejected_for_refund(self):
        d=self.send(self.p())
        before=self.sim.snapshot()
        with self.assertRaises(SimulatorError) as error:self.send(self.refund(d,scenario="insufficient_funds"))
        self.assertEqual(error.exception.code,"ISO8583_INSUFFICIENT_FUNDS_OPERATION")
        self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(self.g.snapshot()["operationCount"],1)

    def test_network_offline_reaches_nexo_failure(self):
        wire=self.sim.prepare(self.sid,"0800",network_code="002")["request"]["wire"]
        self.sim.send(self.sid,wire)
        a=self.send(self.p());self.assertEqual(a["iso8583"]["responseCode"],"91")
        self.assertEqual(response(a)["Response"]["ErrorCondition"],"Unavailable")

    def test_conflict_after_reopen(self):
        self.send(self.p());self.g=Gateway(Database(self.path))
        for p in (self.p("101"),self.p(card="DEMO-LOW"),self.p(scenario="general_decline")):
            with self.assertRaises(GatewayError) as err:self.send(p)
            self.assertEqual(err.exception.code,"SERVICE_ID_CONFLICT")
        with self.assertRaises(GatewayError) as err:self.send(self.p(service="P2"))
        self.assertEqual(err.exception.code,"SALE_TRANSACTION_CONFLICT")
        self.assertEqual(self.sim.snapshot()["processedCount"],1)

    def test_same_semantic_amount_replays(self):
        self.send(self.p("100.00"));self.assertTrue(self.send(self.p("100"))["replayed"])

    def test_wrong_scope_and_unknown_payment(self):
        a=self.send(self.p())
        with self.assertRaises(GatewayError) as err:self.send(self.refund(a,sale="DEMO-OTHER"))
        self.assertEqual(err.exception.status,404)
        with self.assertRaises(GatewayError):self.send(payload(self.sid,reversal("POI-"+"0"*32)))
        self.assertEqual(self.g.snapshot()["operationCount"],1)

    def test_declined_original_is_not_refundable(self):
        a=self.send(self.p(card="DEMO-LOW"))
        with self.assertRaises(GatewayError) as err:self.send(self.refund(a))
        self.assertEqual(err.exception.code,"GATEWAY_ORIGINAL_DECLINED")

    def test_closed_currency_category_card_and_limit(self):
        for p in (self.p(currency="JPY"),self.p(amount="5001"),
                  payload(self.sid,payment()),payload(self.sid,ref_request())):
            with self.assertRaises(GatewayError):self.send(p)
        self.assertEqual(self.sim.snapshot()["processedCount"],0)

    def test_shared_direct_iso_refund_updates_gateway_live_status(self):
        a=self.send(self.p())
        wire=self.sim.prepare(self.sid,"0200",original_rrn=a["correlation"]["rrn"],linked_action="refund",amount="30")["request"]["wire"]
        self.sim.send(self.sid,wire)
        self.assertEqual(self.g.snapshot()["payments"][0]["RemainingRefundableAmount"],"70.00")
        b=self.send(self.refund(a,"80"));self.assertEqual(b["iso8583"]["responseCode"],"13")
        self.assertEqual(b["iso8583"]["after"]["posted"],"430.00")

    def test_legacy_retailer_and_gateway_independent(self):
        p=self.p()
        PersistentRetailerEngine(self.db).handle(p.nexo)
        a=self.send(p)
        self.assertEqual(a["iso8583"]["after"]["posted"],"400.00")
        self.assertEqual(self.db.overview()["counts"]["nexo_payments"],1)

    def test_reset_cascades_and_rejects_stale_request(self):
        a=self.send(self.p());self.send(self.refund(a))
        self.sim.reset(self.sid)
        self.assertEqual(self.g.snapshot()["operationCount"],0)
        self.assertEqual(self.db.overview()["counts"]["gateway_operations"],0)
        with self.assertRaises(SimulatorError):self.send(self.p())

    def test_saved_read_has_no_effect(self):
        a=self.send(self.p());before=self.g.snapshot()
        n=self.db.overview()["counts"]["audit_events"]
        b=self.g.operation(self.sid,a["revision"])
        self.assertEqual(a["iso8583"],b["iso8583"]);self.assertEqual(self.g.snapshot(),before)
        self.assertEqual(self.db.overview()["counts"]["audit_events"],n)

    def test_rollback_on_gateway_insert_failure(self):
        with self.db.transaction(write=True) as c:
            c.execute("""CREATE TRIGGER fail_gateway BEFORE INSERT ON gateway_operations
                         BEGIN SELECT RAISE(ABORT,'test'); END""")
        before=self.sim.snapshot()
        with self.assertRaises(StorageError):self.send(self.p())
        self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(self.g.snapshot()["operationCount"],0)

    def test_rollback_on_gateway_audit_failure(self):
        before=self.sim.snapshot()
        with patch.object(self.db,"add_audit",side_effect=StorageError()):
            with self.assertRaises(StorageError):self.send(self.p())
        self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(self.g.snapshot()["operationCount"],0)

    def test_concurrent_same_request_one_effect(self):
        p=self.p()
        with ThreadPoolExecutor(4) as pool:
            outcomes=list(pool.map(lambda _:Gateway(Database(self.path)).send(p),range(4)))
        self.assertEqual(sum(not x["replayed"] for x in outcomes),1)
        self.assertEqual(self.sim.snapshot()["processedCount"],1)
        self.assertEqual(self.g.snapshot()["cards"][0]["posted"],"400.00")

    def test_concurrent_refunds_cannot_overcredit(self):
        a=self.send(self.p())
        requests=[self.refund(a,"70",str(i)) for i in range(2)]
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda p:Gateway(Database(self.path)).send(p),requests))
        self.assertCountEqual([x["iso8583"]["responseCode"] for x in results],["00","13"])
        self.assertEqual(self.g.snapshot()["cards"][0]["posted"],"470.00")

    def test_integrity_of_correlation_on_reopen(self):
        self.send(self.p())
        with self.db.transaction(write=True) as c:
            c.execute("UPDATE gateway_operations SET response_json='{}'")
        with self.assertRaises(StorageError):Database(self.path)
        with self.assertRaises(StorageError):self.g.snapshot()


class MigrationTests(unittest.TestCase):
    def test_upgrade_v4_preserves_linked_journal_and_supports_new_scenario(self):
        from app import storage
        with TemporaryDirectory() as t:
            path=Path(t)/"v4.db"
            old_ddl=Path(t)/"old_operations.sql"
            old_ddl.write_text(storage.ISO8583_OPERATIONS_PATH.read_text(encoding="utf-8").replace(",'insufficient_funds'",""),encoding="utf-8")
            # Create an actual v4 constraint, not just a changed version number.
            with patch.object(storage,"ISO8583_OPERATIONS_PATH",old_ddl):
                db=Database(path);sim=PersistentISO8583Simulator(db);g=Gateway(db);sid=sim.snapshot()["sessionId"]
                w=sim.prepare(sid,"0100",card_id="DEMO-ACTIVE",amount="50")["request"]["wire"]
                sim.send(sid,w)
                p=payload(sid,payment(amount="100"),"DEMO-ACTIVE")
                d=g.send(p)
                r=payload(sid,reversal(d["correlation"]["poiTransactionId"],amount="25"))
                g.send(r)
                with db.transaction(write=True) as conn:
                    old={k:[tuple(row) for row in conn.execute("SELECT * FROM "+k+" ORDER BY rowid")] for k in storage.TABLES}
                    conn.execute("PRAGMA user_version=4")
            # Failure must roll back DDL, copied rows and version together.
            with patch("app.services.gateway.verify_gateway",side_effect=StorageError()):
                with self.assertRaises(StorageError):Database(path)
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],4)
                self.assertNotIn("insufficient_funds",conn.execute("SELECT sql FROM sqlite_master WHERE name='iso8583_operations'").fetchone()[0])
                self.assertEqual(old,{k:conn.execute("SELECT * FROM "+k+" ORDER BY rowid").fetchall() for k in storage.TABLES})
            db=Database(path);sim=PersistentISO8583Simulator(db);g=Gateway(db)
            with db.transaction() as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],5)
                self.assertIsNone(conn.execute("PRAGMA foreign_key_check").fetchone())
                self.assertEqual(old,{k:[tuple(row) for row in conn.execute("SELECT * FROM "+k+" ORDER BY rowid")] for k in storage.TABLES})
            self.assertTrue(sim.send(sid,w)["replayed"])
            self.assertTrue(g.send(p)["replayed"])
            self.assertTrue(g.send(r)["replayed"])
            f=payload(sid,payment("P51","TX-51","1"),"DEMO-ACTIVE","insufficient_funds")
            declined=g.send(f)["iso8583"]
            self.assertEqual(declined["responseCode"],"51")
            self.assertEqual(declined["before"],declined["after"])
            self.assertTrue(Gateway(Database(path)).send(f)["replayed"])

    def test_upgrade_v2_preserves_iso_decisions(self):
        with TemporaryDirectory() as t:
            path=Path(t)/"v2.db";db=Database(path);sim=PersistentISO8583Simulator(db);sid=sim.snapshot()["sessionId"]
            wire=sim.prepare(sid,"0100",card_id="DEMO-ACTIVE",amount="100")["request"]["wire"];sim.send(sid,wire)
            with db.transaction(write=True) as conn:
                before={k:conn.execute("SELECT * FROM "+k+" ORDER BY rowid").fetchall() for k in sorted(V2_TABLES)}
                before={k:[tuple(r) for r in v] for k,v in before.items()}
                conn.execute("DROP TABLE gateway_operations");conn.execute("PRAGMA user_version=2")
            db=Database(path)
            with db.transaction() as conn:
                after={k:[tuple(r) for r in conn.execute("SELECT * FROM "+k+" ORDER BY rowid")] for k in sorted(V2_TABLES)}
                self.assertEqual(before,after)
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],5)
            self.assertTrue(PersistentISO8583Simulator(db).send(sid,wire)["replayed"])
            self.assertEqual(Gateway(db).snapshot()["cards"][0]["reserved"],"100.00")

    def test_upgrade_v2_rolls_back_on_invalid_gateway_verification(self):
        with TemporaryDirectory() as t:
            path=Path(t)/"v2.db";db=Database(path)
            with db.transaction(write=True) as c:c.execute("DROP TABLE gateway_operations");c.execute("PRAGMA user_version=2")
            with patch("app.services.gateway.verify_gateway",side_effect=StorageError()):
                with self.assertRaises(StorageError):Database(path)
            with closing(sqlite3.connect(path)) as c:
                self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],2)
                self.assertFalse(GATEWAY_TABLES & {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")})


class GatewayAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory();self.db=Database(Path(self.tmp.name)/"api.db")
        self.p=patch.object(main,"database",self.db);self.p.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
        self.sid=Gateway(self.db).snapshot()["sessionId"]

    async def asyncTearDown(self):
        await self.client.aclose();self.p.stop();self.tmp.cleanup()

    async def test_http_exchange_and_saved_replay(self):
        body={"sessionId":self.sid,"cardId":"DEMO-ACTIVE","nexo":payment(amount="100")}
        a=await self.client.post("/api/gateway",json=body);self.assertEqual(a.status_code,200,a.text)
        d=a.json()
        b=await self.client.get("/api/gateway/operations/"+str(d["revision"]),params={"sessionId":self.sid})
        self.assertEqual(b.status_code,200,b.text)
        self.assertEqual(b.json()["nexoResponse"],d["nexoResponse"])
        c=await self.client.post("/api/gateway",json=b.json()["request"]);self.assertTrue(c.json()["replayed"])
        self.assertEqual((await self.client.get("/api/gateway")).json()["operationCount"],1)
        self.assertIn("/api/gateway",(await self.client.get("/openapi.json")).json()["paths"])

    async def test_invalid_input_and_absence_of_real_card_fields(self):
        p={"sessionId":self.sid,"cardId":"unapproved","nexo":payment()}
        r=await self.client.post("/api/gateway",json=p);self.assertEqual(r.status_code,400);self.assertNotIn("unapproved",r.text)
        p["cardId"]="DEMO-ACTIVE";p["pan"]="not-demo"
        r=await self.client.post("/api/gateway",json=p);self.assertEqual(r.status_code,400);self.assertNotIn("not-demo",r.text)
        self.assertEqual(Gateway(self.db).snapshot()["operationCount"],0)

    async def test_database_unavailable_and_stale_session(self):
        with patch.object(main,"database",None):
            self.assertEqual((await self.client.get("/api/gateway")).status_code,503)
        self.assertEqual((await self.client.get("/api/gateway/operations/1",params={"sessionId":self.sid})).status_code,404)
        PersistentISO8583Simulator(self.db).reset(self.sid)
        r=await self.client.post("/api/gateway",json={"sessionId":self.sid,"cardId":"DEMO-ACTIVE","nexo":payment()})
        self.assertEqual(r.status_code,409)
