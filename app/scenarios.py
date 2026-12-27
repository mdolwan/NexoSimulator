"""Orchestration des campagnes, API et ligne de commande. Aucune connexion au réseau."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Lock
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.scenario_catalog import BY_ID, CATALOG, catalog

BASE=Path(__file__).resolve().parents[1]
TIMEOUT_SECONDS=60
_MAX_REPORT_BYTES=1_000_000
_LOCK=Lock()

class CampaignRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    scenarioIds: list[Annotated[str,Field(strict=True,min_length=1,max_length=20)]] = Field(min_length=1,max_length=len(CATALOG))

class ScenarioError(Exception):
    def __init__(self,status,code):
        super().__init__(code)
        self.status,self.code=status,code

def selection(ids):
    if not isinstance(ids,list) or not ids or len(ids)>len(CATALOG) or any(not isinstance(s,str) for s in ids):
        raise ScenarioError(400,"INVALID_SCENARIO_SELECTION")
    if len(set(ids))!=len(ids):
        raise ScenarioError(400,"DUPLICATE_SCENARIO_ID")
    if any(s not in BY_ID for s in ids):
        raise ScenarioError(400,"UNKNOWN_SCENARIO_ID")
    return ids

def run_campaign(ids):
    ids=selection(ids)
    if not _LOCK.acquire(blocking=False):
        raise ScenarioError(409,"SCENARIO_CAMPAIGN_BUSY")
    try:
        with tempfile.TemporaryDirectory(prefix="nexosim-campaign-") as root:
            env=os.environ.copy()
            # Supprimer tout chemin vers la base réelle. Le worker définit sa propre base.
            env.pop("NEXOSIM_DB_PATH",None)
            env["NEXOSIM_SCENARIO_ROOT"]=root
            env["PYTHONIOENCODING"]="utf-8"
            env["PYTHONPATH"]=os.pathsep.join(str(p) for p in sys.path if p)
            try:
                result=subprocess.run([sys.executable,"-m","app.scenario_worker"],
                    cwd=BASE,env=env,input=json.dumps(ids),text=True,encoding="utf-8",
                    capture_output=True,timeout=TIMEOUT_SECONDS,check=False)
            except subprocess.TimeoutExpired:
                raise ScenarioError(503,"SCENARIO_CAMPAIGN_TIMEOUT") from None
            except OSError:
                raise ScenarioError(503,"SCENARIO_WORKER_UNAVAILABLE") from None
            if result.returncode!=0 or len(result.stdout.encode("utf-8"))>_MAX_REPORT_BYTES:
                raise ScenarioError(503,"SCENARIO_WORKER_FAILED")
            try:
                report=json.loads(result.stdout)
                if (report["simulation"] is not True or report["officialCertification"] is not False
                    or [row["id"] for row in report["cases"]]!=ids
                    or report["summary"]["total"]!=len(ids)):
                    raise ValueError()
            except (ValueError,TypeError,KeyError):
                raise ScenarioError(503,"SCENARIO_WORKER_FAILED") from None
            return report
    finally:
        _LOCK.release()

def cli():
    parser=argparse.ArgumentParser(description="Campagne de tests locale NexoSimulator (démo, pas de certification).")
    parser.add_argument("--list",action="store_true",help="Lister les scénarios")
    parser.add_argument("--case",action="append",dest="ids",help="ID à exécuter (répétable) ; défaut : tous")
    parser.add_argument("--output",help="Écrire le rapport JSON dans un nouveau fichier")
    args=parser.parse_args()
    if args.list:
        for s in CATALOG: print(f"{s.id} | {s.protocol} | {s.title}")
        return 0
    try:
        report=run_campaign(args.ids or list(BY_ID))
        out=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
        if args.output:
            with Path(args.output).open("x",encoding="utf-8") as file: file.write(out)
            print(f"{report['summary']['passed']}/{report['summary']['total']} scénarios PASS ; rapport enregistré.")
        else:
            print(out,end="")
        return 0 if report["status"]=="PASS" else 1
    except (ScenarioError,OSError) as exc:
        print(f"Campagne non terminée : {getattr(exc,'code','REPORT_DESTINATION_UNAVAILABLE')}",file=sys.stderr)
        return 2

if __name__=="__main__":
    sys.exit(cli())
