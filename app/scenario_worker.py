"""Processus de campagne isolé. Ne jamais importer main avant de définir la base temporaire."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from uuid import uuid4

import httpx
from app.scenario_catalog import BY_ID, CATALOG_VERSION
from app.scenario_cases import HANDLERS, NEXO, ISO, payment, ref_request, batch
from app.storage import Database, utc_now
from app.services.persistent_engines import PersistentRetailerEngine, PersistentIsoFlowEngine
from app.services.persistent_iso8583 import PersistentISO8583Simulator
from app.services.journey import JourneyLab
from app.services.smartcard import SmartcardLab
from app.services.contactless import ContactlessLab

class StopCase(Exception):
    """Un contrôle préalable a échoué ; les contrôles dépendants ne sont pas exécutés."""

def brief(value):
    """Valeurs de contrôle uniquement (jamais de corps de requête ou réponse brute)."""
    if value is None or isinstance(value,(bool,int,float)): return value
    if isinstance(value,str): return value[:180]
    if isinstance(value,(list,tuple)): return [brief(v) for v in value[:25]]
    return "[valeur non scalaire]"

class CaseContext:
    def __init__(self,main,db_path,client):
        self.main,self.db_path,self.client=main,db_path,client
        self.checks=[]
        self.reopen()

    def reopen(self):
        # main n'existe ici que dans le processus enfant. Aucun patch du serveur réel.
        db=Database(self.db_path)
        self.main.database=db
        self.main.retailer_engine=PersistentRetailerEngine(db)
        self.main.iso_flow_engine=PersistentIsoFlowEngine(db)
        # Rebind every newer adapter too: otherwise it would use startup.db
        # and share the card session between independent campaign cases.
        self.main.iso8583_simulator=PersistentISO8583Simulator(db)
        self.main.journey_lab=JourneyLab()
        self.main.card_lab=SmartcardLab()
        self.main.contactless_lab=ContactlessLab()

    def eq(self,label,expected,actual,fatal=False):
        success=expected==actual and type(expected) is type(actual)
        self.checks.append({"label":label,"expected":brief(expected),"actual":brief(actual),
                            "status":"PASS" if success else "FAIL"})
        if not success and fatal: raise StopCase()
        return success

    async def send(self,method,path,http=200,**kwargs):
        # ASGITransport dirige les appels vers main.app sans port, DNS ou réseau.
        response=await self.client.request(method,path,**kwargs)
        short=path if "/FLOW-" not in path else ISO+"/{flow_id}"+("/advance" if path.endswith("/advance") else "")
        self.eq(method+" "+short+" — HTTP",http,response.status_code,fatal=True)
        try:
            data=response.json()
        except ValueError:
            self.eq("Corps JSON valide",True,False,fatal=True)
        self.eq("Réponse JSON objet",True,isinstance(data,dict),fatal=True)
        self.eq("Marqueur simulation",True,data.get("simulation"),fatal=True)
        return data

    async def retailer(self,req,scenario="approved"):
        data=await self.send("POST",NEXO,json=req,params={"scenario":scenario})
        category=req["SaleToPOIRequest"]["MessageHeader"]["MessageCategory"]
        return data["SaleToPOIResponse"][category+"Response"]

    async def pay(self,scenario="approved"):
        return await self.retailer(payment(),scenario)

    async def approve(self):
        data=await self.pay()
        self.eq("Prérequis : paiement approuvé","APPROVED",data["PaymentStatus"]["State"],fatal=True)
        return data["PaymentStatus"]["POITransactionID"]

    async def status(self):
        return await self.retailer(ref_request())

    async def submit(self,req=None,scenario="accept",http=200):
        return await self.send("POST",ISO+"/pain001",http=http,params={"scenario":scenario},json=req if req is not None else batch())

    async def advance(self,fid,action,http=200):
        return await self.send("POST",ISO+"/"+fid+"/advance",http=http,
                               json={"ActionID":"DEMO-ACT-"+action.upper(),"Action":action})

    async def dispatched(self,amounts=("100.00",)):
        initial=await self.submit(batch(amounts))
        self.eq("Prérequis : lot accepté","ACCEPTED",initial["stage"],fatal=True)
        r=await self.advance(initial["flowId"],"dispatch")
        self.eq("Prérequis : émission effectuée","DISPATCHED",r["stage"],fatal=True)
        return initial["flowId"]

    async def statement(self,aid):
        return await self.send("GET",ISO+"/statements/"+aid)

    async def overview(self):
        return await self.send("GET","/api/storage/overview")

    async def count(self,key,expected):
        data=await self.overview()
        self.eq("Nombre enregistré : "+key,expected,data["counts"][key])

    async def balances(self,a,b,ledger):
        data=await self.overview()
        accounts={account["accountId"]:account["balance"] for account in data["accounts"]}
        self.eq("Solde DEMO-A (EUR)",a,accounts.get("DEMO-A"))
        self.eq("Solde DEMO-B (EUR)",b,accounts.get("DEMO-B"))
        self.eq("Nombre d'écritures débit/crédit",ledger,data["counts"]["iso_ledger_entries"])
        # Contrôle supplémentaire de conservation du montant total des deux comptes.
        from decimal import Decimal
        self.eq("Somme des soldes (EUR)","1500.00",format(sum(map(Decimal,accounts.values())), ".2f"))

async def one_case(main,client,root,sid):
    start=perf_counter()
    meta=BY_ID[sid].public()
    context=None
    error=None
    try:
        # Chaque cas est indépendant et initialisé avec les soldes de départ.
        context=CaseContext(main,root/(sid+".db"),client)
        await HANDLERS[sid](context)
    except StopCase:
        pass
    except Exception:
        # Ne jamais envoyer de trace, d'objet de validation ou de donnée brute au client.
        error="SCENARIO_EXECUTION_ERROR"
    checks=context.checks if context else []
    if not checks and not error:
        error="NO_CHECK_EXECUTED"
    status="ERROR" if error else ("FAIL" if any(x["status"]=="FAIL" for x in checks) else "PASS")
    return meta | {"status":status,"durationMs":round((perf_counter()-start)*1000),
                   "checks":checks,"errorCode":error}

async def run(ids,root):
    # Le fichier ne peut être la base du développeur : root est créé par TemporaryDirectory.
    os.environ["NEXOSIM_DB_PATH"]=str(root/"startup.db")
    import main
    now=utc_now()
    start=perf_counter()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app,raise_app_exceptions=False),
                                 base_url="http://localhost",trust_env=False) as client:
        cases=[await one_case(main,client,root,sid) for sid in ids]
    summary={s.lower():sum(row["status"]==s for row in cases) for s in ("PASS","FAIL","ERROR")}
    total_checks=sum(len(row["checks"]) for row in cases)
    return {"runId":str(uuid4()),"catalogVersion":CATALOG_VERSION,"applicationVersion":main.app.version,
            "startedAt":now,"durationMs":round((perf_counter()-start)*1000),
            "simulation":True,"officialCertification":False,"isolation":"TEMPORARY_SQLITE_PER_SCENARIO",
            "status":"PASS" if summary["pass"]==len(cases) else "FAIL",
            "summary":{"total":len(cases),"passed":summary["pass"],"failed":summary["fail"],
                       "errors":summary["error"],"checks":total_checks,
                       "failedChecks":sum(ch["status"]=="FAIL" for row in cases for ch in row["checks"])},
            "cases":cases}

def main_worker():
    ids=json.load(sys.stdin)
    if (not isinstance(ids,list) or not ids or any(not isinstance(s,str) or s not in BY_ID for s in ids)
            or len(ids)!=len(set(ids)) or len(ids)>len(BY_ID)):
        return 2
    # Le parent crée un dossier temporaire puis le nettoie même si ce processus expire.
    with tempfile.TemporaryDirectory(prefix="cases-",dir=os.environ.get("NEXOSIM_SCENARIO_ROOT")) as tmp:
        report=asyncio.run(run(ids,Path(tmp)))
        print(json.dumps(report,ensure_ascii=True,allow_nan=False,separators=(",",":")))
    return 0

if __name__=="__main__":
    sys.exit(main_worker())
