"""Contrôle facultatif des interactions JS (Node >= 18, DOM simulé, pas de rendu)."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from lxml import html

BASE=Path(__file__).resolve().parents[1]

def spec(element):
    return {"tag":element.tag,"attrs":dict(element.attrib),"text":element.text or "",
            "children":[spec(c) for c in element if isinstance(c.tag,str)]}

def run():
    node=shutil.which("node")
    if not node:
        raise SystemExit("Node.js >= 18 est nécessaire au test UI facultatif.")
    with tempfile.TemporaryDirectory(prefix="nexosim-ui-") as tmp:
        env=os.environ.copy()
        env["NEXOSIM_DB_PATH"]=str(Path(tmp)/"ui-demo.db")
        env["PYTHONPATH"]=os.pathsep.join(str(p) for p in sys.path if p)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        url=f"http://127.0.0.1:{port}"
        server=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port",str(port),"--no-access-log"],
            cwd=BASE,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(trust_env=False,timeout=10) as client:
                for _ in range(120):
                    if server.poll() is not None: raise RuntimeError("Le serveur de test s'est arrêté.")
                    try:
                        if client.get(url+"/health").status_code==200: break
                    except httpx.RequestError: pass
                    time.sleep(.05)
                else:raise RuntimeError("Délai de lancement dépassé.")
                doc=html.fromstring(client.get(url+"/").text)
                result=subprocess.run([node,str(BASE/"tests"/"ui_smoke.cjs"),url],cwd=BASE,
                    input=json.dumps(spec(doc),ensure_ascii=True),encoding="utf-8",timeout=75)
                return result.returncode
        finally:
            server.terminate()
            try:server.wait(10)
            except subprocess.TimeoutExpired:server.kill();server.wait()
if __name__=="__main__":
    sys.exit(run())
