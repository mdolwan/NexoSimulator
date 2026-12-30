"""Contrôles des garde-fous locaux et du générateur de démo."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import httpx
from tests import _db_env
import main
from app import __version__
from app.scenario_cases import payment, NEXO


class LocalHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                        base_url="http://localhost:8001")
        self.addAsyncCleanup(self.client.aclose)

    async def test_untrusted_hosts(self):
        for host in ("example.org", "localhost.example.org", "127.0.0.1:0",
                     "127.0.0.1:65536", "127.0.0.2", "localhost.", "127.0.0.1@evil.test"):
            with self.subTest(host=host):
                response = await self.client.get("/health", headers={"Host": host})
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["code"], "LOCAL_HOST_REQUIRED")

    async def test_valid_hosts(self):
        for host in ("localhost", "localhost:8001", "127.0.0.1:8001", "[::1]:8001"):
            with self.subTest(host=host):
                self.assertEqual((await self.client.get("/health", headers={"Host":host})).status_code,200)

    async def test_duplicate_host(self):
        response = await self.client.get("/health",headers=[("Host","localhost"),("Host","example.org")])
        self.assertEqual(response.status_code,403)

    async def test_origin_different_and_null_denied_without_write(self):
        before = main.database.overview()["counts"]
        for origin in ("https://evil.test","null","http://localhost:9000","http://127.0.0.1:8001"):
            response = await self.client.post(NEXO,json=payment(),headers={"Origin":origin})
            self.assertEqual(response.status_code,403)
            self.assertEqual(response.json()["code"],"CROSS_ORIGIN_DENIED")
        self.assertEqual(before,main.database.overview()["counts"])

    async def test_same_origin_and_non_browser_allowed(self):
        for headers in ({},{"Origin":"http://localhost:8001","Sec-Fetch-Site":"same-origin"}):
            self.assertEqual((await self.client.get("/api/dashboard",headers=headers)).status_code,200)

    async def test_cross_site_get_denied(self):
        before = main.database.overview()["counts"]
        for site in ("cross-site","same-site"):
            response = await self.client.get("/api/iso20022/flow/statements/DEMO-A",headers={"Sec-Fetch-Site":site})
            self.assertEqual(response.status_code,403)
        self.assertEqual(before,main.database.overview()["counts"])

    async def test_security_headers_and_no_inline_handlers(self):
        response = await self.client.get("/")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers["X-Content-Type-Options"],"nosniff")
        self.assertEqual(response.headers["X-Frame-Options"],"DENY")
        self.assertEqual(response.headers["Referrer-Policy"],"no-referrer")
        self.assertEqual(response.headers["Cache-Control"],"no-store")
        self.assertIn("script-src 'self';",response.headers["Content-Security-Policy"])
        self.assertNotIn("onclick=",response.text)
        self.assertIn('id="nexo-send"',response.text)
        self.assertEqual((await self.client.get("/api/storage/overview")).headers["Cache-Control"],"no-store")
        self.assertEqual((await self.client.get("/docs")).status_code,200)

    async def test_console_release_version(self):
        response = await self.client.get("/")
        self.assertEqual(response.status_code,200)
        self.assertIn(f"Version {__version__}",response.text)
        self.assertNotIn("{{ version }}",response.text)

    async def test_openapi_release_version(self):
        doc = (await self.client.get("/openapi.json")).json()
        self.assertEqual(__version__,"3.0.0")
        self.assertEqual(doc["info"]["version"],__version__)
        self.assertIn("403",doc["paths"][NEXO]["post"]["responses"])


class DemoSeedTests(unittest.TestCase):
    def run_cli(self, active, target):
        env = os.environ.copy()
        env["NEXOSIM_DB_PATH"] = str(active)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = os.pathsep.join(str(p) for p in sys.path if p)
        return subprocess.run([sys.executable,"-m","app.demo_seed","--output",str(target)],
                              env=env,cwd=Path(__file__).resolve().parents[1],
                              capture_output=True,text=True,encoding="utf-8",timeout=30)

    def test_seed_new_database_unchanged_active_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            active = Path(root)/"active.db"
            active.write_bytes(b"untouched")
            target = Path(root)/"demo.db"
            result = self.run_cli(active,target)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(active.read_bytes(),b"untouched")
            # Release the SQLite file handle before checking overwrite and cleanup.
            with closing(sqlite3.connect(target)) as conn:
                self.assertEqual(conn.execute("PRAGMA quick_check").fetchone()[0],"ok")
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM nexo_payments").fetchone()[0],6)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM iso_flows").fetchone()[0],4)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM iso_transfers").fetchone()[0],5)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM iso8583_operations").fetchone()[0],4)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM gateway_operations").fetchone()[0],3)
                self.assertEqual(conn.execute("SELECT posted_minor,reserved_minor FROM iso8583_cards WHERE card_id='DEMO-ACTIVE'").fetchone(),(42500,5000))
                self.assertEqual(conn.execute("SELECT response_code FROM iso8583_operations ORDER BY revision").fetchall(),[("00",),("00",),("51",),("00",)])
                self.assertEqual(conn.execute("SELECT balance_minor FROM iso_accounts ORDER BY account_id").fetchall(),[(80000,),(70000,)])
                self.assertEqual(conn.execute("SELECT refunded_minor FROM nexo_payments WHERE state='PARTIALLY_REFUNDED'").fetchone()[0],2500)
            contents=target.read_bytes()
            self.assertNotEqual(self.run_cli(active,target).returncode,0)
            self.assertEqual(target.read_bytes(),contents)

    def test_seed_refuses_missing_active_destination(self):
        with tempfile.TemporaryDirectory() as root:
            active = Path(root)/"active.db"
            self.assertNotEqual(self.run_cli(active,active).returncode,0)
            self.assertFalse(active.exists())
