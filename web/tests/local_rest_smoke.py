"""Real headed Chromium -> owner review -> real pinned TLS local service."""
import datetime,hashlib,http.server,json,os,secrets,socket,ssl,sys,tempfile,threading,time
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from playwright.sync_api import sync_playwright,expect
import uvicorn
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
from local_agent.credential_vault import CredentialVault
from local_agent.rest_local import RestScope,bound_scope
if os.name!='nt':raise SystemExit('Windows DPAPI acceptance only')
with tempfile.TemporaryDirectory(prefix='paos-private-rest-browser-') as tmp:
 root=Path(tmp).resolve();data=root/'agent';data.mkdir();key=secrets.token_urlsafe(32);signing=rsa.generate_private_key(public_exponent=65537,key_size=2048);subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Disposable REST UI service')]);now=datetime.datetime.now(datetime.timezone.utc);cert=x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(signing.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=1)).not_valid_after(now+datetime.timedelta(hours=1)).sign(signing,hashes.SHA256());pin=hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest();(root/'cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM));(root/'key.pem').write_bytes(signing.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.TraditionalOpenSSL,serialization.NoEncryption()));calls=[]
 class Handler(http.server.BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def do_GET(self):
   valid=self.path=='/api/inventory' and self.headers.get('X-API-Key')==key;calls.append(valid)
   if not valid:self.send_error(403);return
   body=json.dumps({'item':'Mango','count':4}).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
 peer=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(root/'cert.pem',root/'key.pem');peer.socket=ctx.wrap_socket(peer.socket,server_side=True);pt=threading.Thread(target=peer.serve_forever,daemon=True);pt.start()
 app=create_app(data);scope=RestScope(grant_id='0'*32,port=peer.server_port,path='/api/inventory',certificate_sha256=pin,fields={'item':'string','count':'integer'});account=bound_scope(scope)[-1];vault=CredentialVault(data);offer=vault.request_approval('rest',account,['rest.read']);grant=vault.approve(offer['approval'],'rest',account,['rest.read'],key)
 sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32);url=f'http://127.0.0.1:{sock.getsockname()[1]}';server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=sock.getsockname()[1],log_level='warning',proxy_headers=False,access_log=False));th=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);th.start()
 try:
  for _ in range(120):
   if server.started:break
   time.sleep(.1)
  assert server.started
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],headless=os.getenv('PERSONAL_AGENT_HEADED')!='1');page=browser.new_page(viewport={'width':1440,'height':960});page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(url+'/') else r.abort());page.goto(url);page.get_by_label('Local access token').fill(app.state.engine.token);page.get_by_role('button',name='Connect securely').click();page.get_by_role('heading',name='What should I do?').wait_for();page.get_by_role('button',name='Plugins',exact=True).click();panel=page.locator('section.panel').filter(has=page.get_by_role('heading',name='Private TLS REST connector'));panel.get_by_label('REST protected grant').select_option(grant['grant_id']);panel.get_by_label('Exact REST port').fill(str(peer.server_port));panel.get_by_label('TLS certificate SHA-256').fill(pin);panel.get_by_role('button',name='Review exact local REST read').click();expect(panel.get_by_role('heading',name='Review exact GET destination, certificate and response schema')).to_be_visible();assert calls==[];panel.get_by_role('button',name='Approve exact local REST read').click();expect(panel.get_by_role('heading',name='Verified structured REST receipt (untrusted data)')).to_be_visible();expect(panel.get_by_text('Mango',exact=False)).to_be_visible();assert calls==[True];assert key not in panel.inner_text()
   if os.getenv('SCREENSHOT_PATH'):panel.scroll_into_view_if_needed();page.screenshot(path=os.environ['SCREENSHOT_PATH'])
   browser.close()
  print('PASS actual Chrome exact owner review -> pinned TLS handshake -> DPAPI API-key authenticated GET -> schema-verified Mango, count 4; no key in UI')
 finally:server.should_exit=True;th.join(20);sock.close();peer.shutdown();peer.server_close();pt.join(5)
