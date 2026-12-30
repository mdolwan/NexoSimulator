"""Indicateurs de phase 7 : cohérence, exactitude, isolation et contrat UI/API."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from collections import Counter
import httpx
from lxml import html

from tests import _db_env
import main
from app.storage import Database
from app.services.persistent_engines import PersistentRetailerEngine, PersistentIsoFlowEngine
from tests.test_retailer import payment, reversal, ref_request
from tests.test_iso_flow import batch, cmd

URL="/api/dashboard"
NEXO="/api/nexo/retailer"
ISO="/api/iso20022/flow"

def amounts(data):
    return {r["currency"]:r for r in data["retailerAmounts"]}

def states(data,key):
    return {r["state"]:r["count"] for r in data[key]}

class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory()
        self.db=Database(Path(self.tmp.name)/"test.db")
        self.patches=[patch.object(main,"database",self.db),
                      patch.object(main,"retailer_engine",PersistentRetailerEngine(self.db)),
                      patch.object(main,"iso_flow_engine",PersistentIsoFlowEngine(self.db))]
        for p in self.patches:p.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://localhost")

    async def asyncTearDown(self):
        await self.client.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    async def get(self,days=7):
        r=await self.client.get(URL,params={"days":days})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.headers["cache-control"],"no-store")
        return r.json()

    async def pay(self,service="P1",amount="100.00",currency="EUR",scenario="approved",txn=None):
        r=await self.client.post(NEXO,json=payment(service=service,txn=txn or "TX-"+service,amount=amount,currency=currency),params={"scenario":scenario})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()["SaleToPOIResponse"]["PaymentResponse"]["PaymentStatus"]["POITransactionID"]

    async def reverse(self,pid,service="R1",amount="25.00",reason="Refund"):
        r=await self.client.post(NEXO,json=reversal(pid,service=service,amount=amount,reason=reason))
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    async def flow(self,suffix,amounts=("100.00",),scenario="accept",action=None):
        r=await self.client.post(ISO+"/pain001",params={"scenario":scenario},json=batch(amounts,suffix=suffix))
        self.assertEqual(r.status_code,200,r.text)
        fid=r.json()["flowId"]
        if action:
            for a in ("dispatch",action) if action!="dispatch" else ("dispatch",):
                r=await self.client.post(ISO+"/"+fid+"/advance",json=cmd(a))
                self.assertEqual(r.status_code,200,r.text)
        return fid

    async def test_empty_dashboard(self):
        d=await self.get()
        self.assertEqual(d["totals"]["payments"],0)
        self.assertEqual(d["totals"]["transfers"],0)
        self.assertEqual(d["totals"]["settledAmount"],"0.00")
        self.assertEqual(d["totals"]["ledgerEntries"],0)
        self.assertEqual(d["recent"],[])
        self.assertEqual(d["retailerAmounts"],[])
        self.assertEqual([x["balance"] for x in d["accounts"]],["1000.00","500.00"])
        self.assertEqual(len(d["activity"]),7)
        self.assertTrue(all(x["payments"]==x["transfers"]==0 for x in d["activity"]))
        self.assertTrue(d["simulation"])

    async def test_retailer_currency_totals_and_cancellations(self):
        pid=await self.pay("P1","100.00");await self.reverse(pid,"R1","25.00")
        await self.pay("P2","60.00","USD","declined")
        await self.pay("P3","500","JPY")
        cancelled=await self.pay("P4","10.00")
        await self.reverse(cancelled,"R2",amount=None,reason="MerchantCancel")
        await self.pay("P5","20.00",scenario="pending")
        full=await self.pay("P6","30.00");await self.reverse(full,"R3","30.00")
        d=await self.get();a=amounts(d);st=states(d,"retailerStates")
        self.assertEqual(d["totals"]["payments"],6)
        self.assertEqual(st["PARTIALLY_REFUNDED"],1)
        self.assertEqual(st["REFUNDED"],1)
        self.assertEqual(st["REVERSED"],1)
        self.assertEqual(st["DECLINED"],1)
        self.assertEqual(st["PENDING"],1)
        self.assertEqual(a["EUR"],{"currency":"EUR","paymentCount":4,"grossApproved":"130.00","refunded":"55.00","netApproved":"75.00"})
        self.assertEqual(a["USD"]["grossApproved"],"0.00")
        self.assertEqual(a["JPY"]["netApproved"],"500")

    async def test_iso_totals_balances_and_status_counts(self):
        await self.flow("1",("100.00",),action="settle")
        await self.flow("2",("50.00",),scenario="reject_at_bank")
        await self.flow("3",("70.00",),action="dispatch")
        await self.flow("4",("100.00","50.00"),action="partial")
        d=await self.get();t=d["totals"]
        self.assertEqual((t["flows"],t["transfers"],t["settledTransfers"],t["ledgerEntries"]),(4,5,2,4))
        self.assertEqual((t["requestedAmount"],t["settledAmount"],t["rejectedAmount"],t["openAmount"]),("370.00","200.00","100.00","70.00"))
        self.assertEqual(states(d,"isoStates"),{"ACCP":0,"PDNG":1,"ACSC":2,"RJCT":2})
        a,b=d["accounts"]
        self.assertEqual((a["balance"],b["balance"]),("800.00","700.00"))
        self.assertEqual((a["debits"],a["credits"],b["debits"],b["credits"]),("200.00","0.00","0.00","200.00"))
        self.assertEqual((a["delta"],b["delta"]),("-200.00","200.00"))

    async def test_idempotent_payment_not_double_counted(self):
        await self.pay("P1")
        await self.pay("P1")
        d=await self.get()
        self.assertEqual(d["totals"]["payments"],1)
        self.assertEqual(amounts(d)["EUR"]["grossApproved"],"100.00")

    async def test_exact_amount_large_cents(self):
        await self.pay("P1","99999999999999.99")
        await self.pay("P2","99999999999999.99")
        a=amounts(await self.get())["EUR"]
        self.assertEqual(a["grossApproved"],"199999999999999.98")

    async def test_activity_period_only_filters_series(self):
        await self.pay("P1")
        await self.pay("P2")
        fid=await self.flow("1",("10.00","10.00"))
        old=(datetime.now(timezone.utc).date()-timedelta(days=12)).isoformat()+"T09:00:00Z"
        with self.db.transaction(write=True) as conn:
            conn.execute("UPDATE nexo_payments SET created_at=? WHERE service_id='P2'",(old,))
            conn.execute("UPDATE iso_flows SET created_at=? WHERE flow_id=?",(old,fid))
        d7,d30=await self.get(7),await self.get(30)
        self.assertEqual(d7["totals"],d30["totals"])
        self.assertEqual(len(d30["activity"]),30)
        self.assertEqual(sum(r["payments"] for r in d7["activity"]),1)
        self.assertEqual(sum(r["payments"] for r in d30["activity"]),2)
        self.assertEqual(sum(r["transfers"] for r in d7["activity"]),0)
        self.assertEqual(sum(r["transfers"] for r in d30["activity"]),2)

    async def test_recent_references_can_resume(self):
        pid=await self.pay();await self.reverse(pid)
        fid=await self.flow("1",action="dispatch")
        d=await self.get()
        p=next(x for x in d["recent"] if x["protocol"]=="NEXO")
        self.assertEqual((p["poiTransactionId"],p["ServiceID"],p["SaleID"],p["POIID"],p["remainingRefundable"]),
                         (pid,"P1","DEMO-SALE","DEMO-POI","75.00"))
        f=next(x for x in d["recent"] if x["protocol"]=="ISO 20022")
        self.assertEqual((f["flowId"],f["state"]), (fid,"DISPATCHED"))
        self.assertEqual((await self.client.get(ISO+"/"+f["flowId"])).json()["stage"],f["state"])

    async def test_recent_limit_and_order(self):
        for i in range(14): await self.pay("P"+str(i))
        d=await self.get()
        self.assertEqual(d["totals"]["payments"],14)
        self.assertEqual(len(d["recent"]),12)
        self.assertEqual(d["recent"][0]["reference"],"TX-P13")
        dates=[x["updatedAt"] for x in d["recent"]]
        self.assertEqual(dates,sorted(dates,reverse=True))

    async def test_read_only_including_bad_queries(self):
        await self.pay()
        with self.db.transaction() as conn:before=list(conn.iterdump())
        await self.get()
        invalid=["?days=0","?days=90","?days=7&days=30","?days=foo","?unknown=1"]
        for query in invalid:
            r=await self.client.get(URL+query)
            self.assertEqual(r.status_code,400,r.text)
            self.assertEqual(r.json()["code"],"INVALID_DASHBOARD_PERIOD")
        with self.db.transaction() as conn:after=list(conn.iterdump())
        self.assertEqual(before,after)

    async def test_unavailable_database(self):
        with patch.object(main,"database",None):
            r=await self.client.get(URL)
        self.assertEqual(r.status_code,503)
        self.assertEqual(r.json()["code"],"DATABASE_UNAVAILABLE")

    async def test_degraded_validator_still_reports_storage(self):
        with patch.object(main,"retailer_validator",None):
            d=await self.get()
            self.assertFalse(d["services"]["retailer"])
            self.assertTrue(d["services"]["database"])

    async def test_campaign_excluded_from_dashboard(self):
        before=await self.get()
        r=await self.client.post("/api/scenarios/run",json={"scenarioIds":["NEX-06","ISO-01"]})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["status"],"PASS")
        after=await self.get()
        for field in ("totals","accounts","recent","retailerStates","isoStates","retailerAmounts","activity"):
            self.assertEqual(before[field],after[field],field)

    async def test_navigation_and_assets(self):
        r=await self.client.get("/")
        self.assertEqual(r.status_code,200)
        doc=html.fromstring(r.text)
        ids=Counter(doc.xpath("//@id"))
        self.assertTrue(all(n==1 for n in ids.values()))
        pages=doc.xpath("//button[@data-page]/@data-page")
        self.assertEqual(set(pages),{"dashboard","retailer","flow","nexo","iso","scenario","storage","iso8583","gateway","emv","smartcard","contactless","journey"})
        for page in pages:self.assertEqual(ids[page+"-content"],1)
        self.assertIn("dashboard-content",doc.xpath('//*[@aria-current="page"]/@id')[0].replace("-tab","-content"))
        for path in doc.xpath("//script/@src")+doc.xpath("//link[@rel='stylesheet']/@href"):
            self.assertTrue(path.startswith("/static/"))
            self.assertEqual((await self.client.get(path)).status_code,200,path)
        for elem in ("retailer-amount","retailer-currency","retailer-response","nexo-response","iso-response","dashboard-recent","gateway-json","gateway-history","gateway-nexo-response","emv-elements","emv-hex","emv-iso-request","smartcard-apdu","smartcard-history","cl-hex","cl-history","jr-timeline","jr-history"):
            self.assertIn(elem,ids)
        openapi=(await self.client.get("/openapi.json")).json()
        self.assertIn(URL,openapi["paths"])
        self.assertEqual(openapi["paths"][URL]["get"]["parameters"][0]["schema"]["enum"],[7,30])
