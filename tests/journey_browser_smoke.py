"""Optional Chromium rendering check: pip install playwright; install Chromium.
Uses an isolated DB and local server. Run: python -m tests.journey_browser_smoke
Set NEXOSIM_CHROMIUM to a system Chromium path if needed.
"""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from playwright.sync_api import sync_playwright, expect

BASE=Path(__file__).resolve().parents[1]

def run():
    with tempfile.TemporaryDirectory(prefix="nexo-journey-browser-") as tmp:
        env=os.environ.copy()
        env["NEXOSIM_DB_PATH"]=str(Path(tmp)/"browser-demo.db")
        env["PYTHONPATH"]=os.pathsep.join(str(p) for p in sys.path if p)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        url=f"http://127.0.0.1:{port}"
        server=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port",str(port),"--no-access-log"],
            cwd=BASE,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(trust_env=False,timeout=10) as client:
                for _ in range(120):
                    if server.poll() is not None:raise RuntimeError("Server stopped.")
                    try:
                        if client.get(url+"/health").status_code==200:break
                    except httpx.RequestError:pass
                    time.sleep(.05)
                else:raise RuntimeError("Server startup timeout.")
            with sync_playwright() as pw:
                options={"headless":True}
                if os.environ.get("NEXOSIM_CHROMIUM"):options["executable_path"]=os.environ["NEXOSIM_CHROMIUM"]
                browser=pw.chromium.launch(**options)
                page=browser.new_page(viewport={"width":1280,"height":760})
                errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(url)
                page.locator("#journey-tab").click()
                expect(page.locator("#jr-prepare")).to_be_enabled()
                page.locator("#jr-mode").select_option("contactless")
                page.locator("#jr-amount").fill("1.00")
                page.locator("#jr-scenario").select_option("insufficient_funds")
                page.locator("#jr-prepare").click()
                expect(page.locator("#jr-send")).to_be_enabled()
                page.locator("#jr-send").click()
                expect(page.locator("#jr-de39")).to_have_text("51")
                expect(page.locator("#jr-count")).to_have_text("1")
                expect(page.locator("#jr-posted")).to_have_text("500.00 EUR")
                expect(page.locator("#jr-nexo")).to_have_text("Failure")
                dialog=page.locator("#jr-step-dialog")
                for name,locator,content in [
                    ("REQA","#jr-request","26"),
                    ("0200","#jr-request",'"55"'),
                    ("0210","#jr-response",'"39": "51"'),
                    ("PaymentResponse","#jr-response","Failure")]:
                    row=page.locator("#jr-timeline tr").filter(has=page.get_by_role("cell",name=name,exact=True))
                    button=row.get_by_role("button",name="Voir")
                    button.click()
                    expect(dialog).to_be_visible()
                    expect(dialog).to_be_in_viewport()
                    expect(page.locator("#jr-message-title")).to_contain_text(name)
                    expect(page.locator(locator)).to_contain_text(content)
                    page.locator("#jr-close-step").click()
                    expect(dialog).not_to_be_visible()
                    expect(button).to_be_focused()
                page.locator("#jr-timeline tr").first.get_by_role("button",name="Voir").click()
                page.keyboard.press("Escape")
                expect(dialog).not_to_be_visible()
                page.locator("#jr-history").get_by_role("button",name="Consulter").first.click()
                history=page.locator("#jr-history-dialog")
                expect(history).to_be_visible()
                expect(history).to_be_in_viewport()
                expect(page.locator("#jr-hist-de39")).to_have_text("51")
                expect(page.locator("#jr-hist-nexo")).to_have_text("Failure")
                expect(page.locator("#jr-hist-impact")).to_contain_text("500.00 EUR")
                expect(page.locator("#jr-count")).to_have_text("1")
                page.locator("#jr-close-history").click()
                expect(history).not_to_be_visible()
                expect(page.locator("#jr-history").get_by_role("button",name="Consulter").first).to_be_focused()
                page.locator("#jr-history").get_by_role("button",name="Consulter").first.click()
                page.locator("#jr-load-history").click()
                expect(history).not_to_be_visible()
                expect(page.locator("#jr-result-panel")).to_be_in_viewport()
                expect(page.locator("#jr-source")).to_contain_text("reconstruite")
                expect(page.locator("#jr-scenario")).to_have_value("insufficient_funds")
                page.locator("#jr-replay").click()
                expect(page.locator("#jr-status")).to_contain_text("Rejeu")
                expect(page.locator("#jr-count")).to_have_text("1")
                expect(page.locator("#jr-posted")).to_have_text("500.00 EUR")
                page.set_viewport_size({"width":390,"height":740})
                page.locator("#jr-timeline tr").first.get_by_role("button",name="Voir").click()
                expect(dialog).to_be_visible();expect(dialog).to_be_in_viewport()
                page.locator("#jr-close-step").click()
                page.locator("#jr-history").get_by_role("button",name="Consulter").first.click()
                expect(history).to_be_visible();expect(history).to_be_in_viewport()
                expect(page.locator("#jr-hist-de39")).to_have_text("51")
                page.keyboard.press("Escape");expect(history).not_to_be_visible()
                assert not errors,errors
                browser.close()
            print("Chromium UI PASS: actual step and history modals, read-only view, navigation to loaded decision, Escape, focus, mobile viewport, decline and replay.")
        finally:
            server.terminate()
            try:server.wait(10)
            except subprocess.TimeoutExpired:server.kill();server.wait()

if __name__=="__main__":run()
