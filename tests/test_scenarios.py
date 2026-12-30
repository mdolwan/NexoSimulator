"""Contrats d'une campagne HTTP isolée et protection de la base principale."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import httpx
from tests import _db_env
import main
from app import scenarios
from app.scenario_catalog import BY_ID,CATALOG,catalog
from app.scenario_cases import HANDLERS,payment
from app.scenario_worker import one_case
from app.storage import Database
from app.retailer_models import RetailerEnvelope
from app.services.persistent_engines import PersistentRetailerEngine

class ScenarioRunnerTests(unittest.TestCase):
    def test_catalog_matches_handlers(self):
        self.assertEqual(len(CATALOG),33)
        self.assertEqual(len(CATALOG),len(BY_ID))
        self.assertEqual(set(BY_ID),set(HANDLERS))
        self.assertEqual(set(s.category for s in CATALOG),{"NORMAL","EXCEPTION"})
        self.assertFalse(catalog()["officialCertification"])

    def test_full_campaign_through_real_api(self):
        report=scenarios.run_campaign(list(BY_ID))
        from app import __version__
        self.assertEqual(report["applicationVersion"],__version__)
        self.assertEqual(report["status"],"PASS",report["cases"])
        self.assertEqual(report["summary"]["total"],33)
        self.assertEqual(report["summary"]["passed"],33)
        self.assertEqual(report["summary"]["errors"],0)
        self.assertEqual(report["summary"]["failedChecks"],0)
        self.assertGreaterEqual(report["summary"]["checks"],400)
        self.assertEqual(report["summary"]["checks"],sum(len(c["checks"]) for c in report["cases"]))
        # Le timeout et le refus sont des résultats attendus, pas des échecs de test.
        timeout=next(c for c in report["cases"] if c["id"]=="NEX-08")
        self.assertTrue(any(x["expected"]==504 and x["actual"]==504 and x["status"]=="PASS" for x in timeout["checks"]))
        over=next(c for c in report["cases"] if c["id"]=="NEX-06")
        self.assertTrue(any(x["expected"]=="REFUND_EXCEEDS_BALANCE" and x["status"]=="PASS" for x in over["checks"]))
        self.assertFalse(report["officialCertification"])
        self.assertEqual(report["isolation"],"TEMPORARY_SQLITE_PER_SCENARIO")

    def test_main_database_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"main.db"
            db=Database(path)
            PersistentRetailerEngine(db).handle(RetailerEnvelope.model_validate(payment(amount="352.00")))
            with db.transaction() as conn: before=list(conn.iterdump())
            # Le worker ne peut pas ouvrir par erreur ce fichier existant.
            with patch.dict(os.environ,{"NEXOSIM_DB_PATH":str(path)}):
                report=scenarios.run_campaign(["NEX-05","DB-01","ISO-01","ISO-11","C8583-01","JNY-01","JNY-02","JNY-03"])
            self.assertEqual(report["status"],"PASS")
            with db.transaction() as conn: after=list(conn.iterdump())
            self.assertEqual(before,after)
            self.assertEqual(db.overview()["recentNexoPayments"][0]["amount"],"352.00")

    def test_selected_order_and_independence(self):
        ids=["ISO-05","ISO-01","NEX-06","NEX-01"]
        report=scenarios.run_campaign(ids)
        self.assertEqual([x["id"] for x in report["cases"]],ids)
        self.assertEqual(report["summary"]["passed"],4)

    def test_card_campaign_cases_are_independent(self):
        ids=["JNY-02","C8583-01","GW-01","JNY-03","JNY-01","EMV-01"]
        report=scenarios.run_campaign(ids)
        self.assertEqual(report["status"],"PASS",report["cases"])
        self.assertEqual([x["id"] for x in report["cases"]],ids)
        self.assertEqual(report["summary"]["passed"],6)

    def test_invalid_selection(self):
        for value,code in (([],"INVALID_SCENARIO_SELECTION"),(["BOGUS"],"UNKNOWN_SCENARIO_ID"),
                           (["NEX-01","NEX-01"],"DUPLICATE_SCENARIO_ID"),
                           ([123],"INVALID_SCENARIO_SELECTION"),("NEX-01","INVALID_SCENARIO_SELECTION")):
            with self.subTest(value=value),self.assertRaises(scenarios.ScenarioError) as err:
                scenarios.run_campaign(value)
            self.assertEqual(err.exception.code,code)

    def test_unavailable_worker_and_lock_release(self):
        with patch.object(scenarios.subprocess,"run",side_effect=OSError("PRIVATE_PATH")):
            with self.assertRaises(scenarios.ScenarioError) as exc: scenarios.run_campaign(["NEX-01"])
        self.assertEqual(exc.exception.code,"SCENARIO_WORKER_UNAVAILABLE")
        self.assertNotIn("PRIVATE_PATH",str(exc.exception))
        self.assertTrue(scenarios._LOCK.acquire(False));scenarios._LOCK.release()

    def test_worker_timeout_and_lock_release(self):
        with patch.object(scenarios.subprocess,"run",side_effect=subprocess.TimeoutExpired("worker",60)):
            with self.assertRaises(scenarios.ScenarioError) as exc: scenarios.run_campaign(["NEX-01"])
        self.assertEqual(exc.exception.code,"SCENARIO_CAMPAIGN_TIMEOUT")
        self.assertTrue(scenarios._LOCK.acquire(False));scenarios._LOCK.release()

    def test_bad_worker_report_rejected(self):
        for stdout,rc in (("bad json",0),("{}",0),('{"simulation":true}',1)):
            with self.subTest(stdout=stdout,rc=rc),patch.object(scenarios.subprocess,"run",
                    return_value=subprocess.CompletedProcess([],rc,stdout,"PRIVATE_TRACE")):
                with self.assertRaises(scenarios.ScenarioError) as exc: scenarios.run_campaign(["NEX-01"])
            self.assertEqual(exc.exception.code,"SCENARIO_WORKER_FAILED")
            self.assertNotIn("PRIVATE_TRACE",str(exc.exception))

    def test_concurrent_campaign_rejected(self):
        self.assertTrue(scenarios._LOCK.acquire(False))
        try:
            with self.assertRaises(scenarios.ScenarioError) as exc:scenarios.run_campaign(["NEX-01"])
            self.assertEqual(exc.exception.status,409)
        finally:scenarios._LOCK.release()

class ScenarioClassificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_unexpected_comparison_reported_fail(self):
        # Exécuter un parcours avec un résultat volontairement erroné, sans toucher main.
        from app.scenario_worker import CaseContext
        class FakeContext:
            eq=CaseContext.eq
            def __init__(self,*args):self.checks=[]
        async def handler(ctx):
            ctx.eq("Contrôle divergent","APPROVED","DECLINED",fatal=True)
        with patch("app.scenario_worker.CaseContext",FakeContext),patch.dict(HANDLERS,{"NEX-01":handler}):
            row=await one_case(None,None,Path("."),"NEX-01")
        self.assertEqual(row["status"],"FAIL")
        self.assertEqual(row["checks"][0]["actual"],"DECLINED")
        self.assertEqual(row["checks"][0]["expected"],"APPROVED")

    async def test_technical_error_distinguished(self):
        class FakeContext:
            def __init__(self,*args):self.checks=[]
        async def handler(ctx):raise RuntimeError("PRIVATE_TRACE")
        with patch("app.scenario_worker.CaseContext",FakeContext),patch.dict(HANDLERS,{"NEX-01":handler}):
            row=await one_case(None,None,Path("."),"NEX-01")
        self.assertEqual(row["status"],"ERROR")
        self.assertEqual(row["errorCode"],"SCENARIO_EXECUTION_ERROR")
        self.assertNotIn("PRIVATE_TRACE",json.dumps(row))

class ScenarioApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")
    async def asyncTearDown(self):
        await self.client.aclose()

    async def test_catalog_and_assets(self):
        response=await self.client.get("/api/scenarios/catalog")
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.json()["scenarios"]),33)
        self.assertIn("scenario-content",(await self.client.get("/")).text)
        self.assertEqual((await self.client.get("/static/scenarios.js")).status_code,200)
        op=(await self.client.get("/openapi.json")).json()["paths"]["/api/scenarios/run"]["post"]
        self.assertIn("requestBody",op)
        self.assertIn("409",op["responses"])

    async def test_real_api_report_and_no_main_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Database(Path(tmp)/"main.db")
            with patch.object(main,"database",db),patch.object(main,"retailer_engine",PersistentRetailerEngine(db)):
                before=db.overview()
                r=await self.client.post("/api/scenarios/run",json={"scenarioIds":["NEX-06","ISO-07"]})
                self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(r.json()["summary"]["passed"],2)
                self.assertEqual(db.overview(),before)

    async def test_invalid_requests_rejected(self):
        for payload,code in (({},"INVALID_REQUEST"),({"scenarioIds":[]},"INVALID_REQUEST"),
            ({"scenarioIds":["NEX-01"],"url":"http://example.test"},"INVALID_REQUEST"),
            ({"scenarioIds":["NEX-500"]},"UNKNOWN_SCENARIO_ID"),
            ({"scenarioIds":["NEX-01","NEX-01"]},"DUPLICATE_SCENARIO_ID"),
            ({"scenarioIds":[1]},"INVALID_REQUEST")):
            with self.subTest(payload=payload):
                r=await self.client.post("/api/scenarios/run",json=payload)
                self.assertEqual(r.status_code,400,r.text)
                self.assertEqual(r.json()["code"],code)
        r=await self.client.post("/api/scenarios/run",content="bad",headers={"content-type":"text/plain"})
        self.assertEqual(r.status_code,415)

    async def test_report_fail_is_a_completed_http_response(self):
        result={"status":"FAIL","summary":{"total":1,"passed":0,"failed":1,"errors":0}}
        with patch.object(main,"run_campaign",return_value=result):
            r=await self.client.post("/api/scenarios/run",json={"scenarioIds":["NEX-01"]})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["status"],"FAIL")

    async def test_worker_error_safe(self):
        with patch.object(main,"run_campaign",side_effect=scenarios.ScenarioError(503,"SCENARIO_CAMPAIGN_TIMEOUT")):
            r=await self.client.post("/api/scenarios/run",json={"scenarioIds":["NEX-01"]})
        self.assertEqual(r.status_code,503)
        self.assertEqual(r.json()["code"],"SCENARIO_CAMPAIGN_TIMEOUT")
