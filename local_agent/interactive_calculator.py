"""Exact generated offline calculator and optional real Chromium acceptance."""
from __future__ import annotations
import base64
import hashlib
from threading import BoundedSemaphore
from .browser_lab import _available, _browser_path

_SLOT=BoundedSemaphore(1)
_SCRIPT="""const a=document.getElementById('left'),b=document.getElementById('right'),op=document.getElementById('operation'),out=document.getElementById('result');
document.getElementById('calculate').addEventListener('click',()=>{
const x=a.valueAsNumber,y=b.valueAsNumber;
if(!Number.isInteger(x)||!Number.isInteger(y)||Math.abs(x)>1000||Math.abs(y)>1000){out.textContent='Invalid integer input';return;}
switch(op.value){case 'add':out.textContent=String(x+y);break;case 'subtract':out.textContent=String(x-y);break;case 'multiply':out.textContent=String(x*y);break;default:out.textContent='Invalid operation';}
});"""
_SCRIPT_SHA=base64.b64encode(hashlib.sha256(_SCRIPT.encode()).digest()).decode()
CSP="default-src 'none'; script-src 'sha256-"+_SCRIPT_SHA+"'; connect-src 'none'; form-action 'none'; base-uri 'none'; object-src 'none'; frame-src 'none'; worker-src 'none'"


def artifact(spec):
    from .coding_workbench import Spec
    spec=Spec(**spec).model_dump()
    choices="".join("<option value='"+op+"'"+(" selected" if op==spec["operation"] else "")+">"+op+"</option>"
                    for op in ("add","subtract","multiply"))
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            '<meta http-equiv="Content-Security-Policy" content="'+CSP+'">'
            "<title>Generated offline calculator</title></head><body><main>"
            "<h1>Generated offline calculator</h1><p>Bounded integers, no network or external services.</p>"
            "<label for='left'>Left operand</label><input id='left' type='number' min='-1000' max='1000' step='1' value='"+str(spec["left"])+"'>"
            "<label for='operation'>Operation</label><select id='operation'>"+choices+"</select>"
            "<label for='right'>Right operand</label><input id='right' type='number' min='-1000' max='1000' step='1' value='"+str(spec["right"])+"'>"
            "<button type='button' id='calculate'>Calculate</button><output id='result' aria-live='polite'></output>"
            "</main><script>"+_SCRIPT+"</script></body></html>").encode()


def vectors(spec):
    a,b=spec["left"],spec["right"]
    expected={"add":a+b,"subtract":a-b,"multiply":a*b}[spec["operation"]]
    return [{"operation":spec["operation"],"left":a,"right":b,"expected":str(expected)},
            {"operation":"add","left":-8,"right":3,"expected":"-5"},
            {"operation":"subtract","left":4,"right":9,"expected":"-5"},
            {"operation":"multiply","left":7,"right":6,"expected":"42"},
            {"operation":"add","left":1001,"right":2,"expected":"Invalid integer input"}]


def verify_receipt(spec,data,receipt):
    if (not isinstance(receipt,dict) or receipt.get("action")!="chromium_interactive_acceptance"
        or receipt.get("artifact_sha256")!=hashlib.sha256(data).hexdigest()
        or receipt.get("test")!="passed" or receipt.get("network_requests")!=0
        or receipt.get("browser_rendered") is not True or receipt.get("vectors")!=[
            {**v,"actual":v["expected"]} for v in vectors(spec)]):
        raise ValueError("Interactive browser receipt invalid")


def accept(spec,data,active):
    if data!=artifact(spec):raise ValueError("Only exact generated calculator is allowed")
    if not _available():raise OSError("Optional Chromium/Playwright unavailable")
    if not _SLOT.acquire(blocking=False):raise OSError("Calculator browser acceptance busy")
    try:
        from playwright.sync_api import sync_playwright, Error
        try:
            active()
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=_browser_path(),timeout=8000,
                    proxy={"server":"http://127.0.0.1:1"},args=["--proxy-bypass-list=<-loopback>","--disable-background-networking"])
                try:
                    ctx=browser.new_context(service_workers="block",accept_downloads=False)
                    ctx.set_default_timeout(2500)
                    requests=[];errors=[];results=[]
                    def deny(route):
                        requests.append(1)
                        route.abort()
                    ctx.route("**/*",deny)
                    if not hasattr(ctx,"route_web_socket"):raise OSError("Browser lacks socket blocking")
                    ctx.route_web_socket("**/*",lambda ws:(requests.append(1),ws.close()))
                    page=ctx.new_page()
                    page.on("pageerror",lambda error:errors.append(1))
                    page.set_content(data.decode(),wait_until="domcontentloaded",timeout=3000)
                    if page.title()!="Generated offline calculator":raise OSError("Calculator not rendered")
                    for index,v in enumerate(vectors(spec)):
                        active()
                        if index==0:
                            if (page.locator("#left").input_value()!=str(v["left"]) or page.locator("#right").input_value()!=str(v["right"])
                                    or page.locator("#operation").input_value()!=v["operation"]):
                                raise OSError("Generated initial controls mismatch")
                        else:
                            page.locator("#left").fill(str(v["left"]))
                            page.locator("#right").fill(str(v["right"]))
                            page.locator("#operation").select_option(v["operation"])
                        active()
                        page.get_by_role("button",name="Calculate",exact=True).click()
                        actual=page.locator("#result").inner_text()
                        if actual!=v["expected"]:raise OSError("Interactive acceptance result mismatch")
                        results.append({**v,"actual":actual})
                    active()
                    if requests or errors or len(ctx.pages)!=1 or page.url!="about:blank":
                        raise OSError("Interactive calculator network or render invariant failed")
                    result={"action":"chromium_interactive_acceptance","browser_rendered":True,"test":"passed",
                            "artifact_sha256":hashlib.sha256(data).hexdigest(),"vectors":results,
                            "network_requests":len(requests)}
                finally:
                    browser.close()
            active()
            verify_receipt(spec,data,result)
            return result
        except Error:
            raise OSError("Interactive Chromium acceptance did not complete") from None
    finally:
        _SLOT.release()
