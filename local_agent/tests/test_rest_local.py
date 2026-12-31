"""Actual TLS and Windows DPAPI acceptance; disposable read-only service."""
import datetime,hashlib,http.server,json,os,secrets,ssl,tempfile,threading,unittest
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.credential_vault import CredentialVault
from local_agent.rest_local import RestScope,bound_scope,LocalRestError

class ActualLocalRest(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt','Windows DPAPI production provider required')
    def test_actual_auth_tls_schema_pin_replay_redaction_and_revocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();data=root/'agent';data.mkdir();key=secrets.token_urlsafe(32)
            signing=rsa.generate_private_key(public_exponent=65537,key_size=2048)
            subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Private REST acceptance')]);now=datetime.datetime.now(datetime.timezone.utc)
            cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(signing.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(minutes=1)).not_valid_after(now+datetime.timedelta(hours=1)).sign(signing,hashes.SHA256()))
            pin=hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest();(root/'cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM));(root/'key.pem').write_bytes(signing.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.TraditionalOpenSSL,serialization.NoEncryption()))
            calls=[];mode=['good'];header=['X-API-Key'];expected={'item':'Mango','count':4,'active':True}
            class Handler(http.server.BaseHTTPRequestHandler):
                def handle(self):
                    try:super().handle()
                    except (ConnectionResetError,ssl.SSLError):pass # expected when wrong-pin client closes before HTTP
                def log_message(self,*args):pass
                def do_GET(self):
                    authorized=self.headers.get(header[0])==('Bearer '+key if header[0]=='Authorization' else key)
                    calls.append((self.path,authorized))
                    if self.path!='/api/inventory' or not authorized:self.send_error(403);return
                    if mode[0]=='redirect':self.send_response(302);self.send_header('Location','https://127.0.0.1:8790/private');self.end_headers();return
                    value=expected if mode[0]=='good' else {**expected,'item':key} if mode[0]=='echo' else {**expected,'extra':1}
                    body=json.dumps(value).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(root/'cert.pem',root/'key.pem');server.socket=ctx.wrap_socket(server.socket,server_side=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                app=create_app(data);client=TestClient(app);auth={'Authorization':'Bearer '+app.state.engine.token};vault=CredentialVault(data)
                fields={'item':'string','count':'integer','active':'boolean'}
                def make_grant(fingerprint=pin,style='api_key'):
                    payload={'grant_id':'0'*32,'port':server.server_port,'path':'/api/inventory','certificate_sha256':fingerprint,'auth_header':style,'fields':fields}
                    account=bound_scope(RestScope(**payload))[-1];offer=vault.request_approval('rest',account,['rest.read']);grant=vault.approve(offer['approval'],'rest',account,['rest.read'],key);payload['grant_id']=grant['grant_id'];return payload
                def preview(payload):
                    r=client.post('/api/connectors/rest/preview',headers=auth,json=payload);self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()['network_used']);self.assertNotIn(key,r.text);return r.json()['approval_token']
                def execute(payload,token):return client.post('/api/connectors/rest/read',headers=auth,json={**payload,'approval_token':token})
                payload=make_grant();self.assertEqual(client.post('/api/connectors/rest/preview',json=payload).status_code,401)
                self.assertEqual(calls,[]);token=preview(payload);self.assertEqual(calls,[])
                wrong=execute({**payload,'path':'/api/other'},token);self.assertEqual(wrong.status_code,403);self.assertEqual(calls,[])
                token=preview(payload);r=execute(payload,token);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data'],expected);self.assertTrue(r.json()['certificate_verified']);self.assertEqual(calls,[('/api/inventory',True)]);self.assertNotIn(key,r.text)
                self.assertEqual(execute(payload,token).status_code,403)
                pin_wrong=make_grant('a'*64);n=len(calls);self.assertEqual(execute(pin_wrong,preview(pin_wrong)).status_code,502);self.assertEqual(len(calls),n)
                for bad in ('echo','redirect','extra'):
                    mode[0]=bad;r=execute(payload,preview(payload));self.assertEqual(r.status_code,502);self.assertNotIn(key,r.text)
                mode[0]='good';header[0]='Authorization';bearer=make_grant(style='bearer');r=execute(bearer,preview(bearer));self.assertEqual(r.status_code,200,r.text);self.assertTrue(calls[-1][1]);self.assertNotIn(key,r.text)
                token=preview(payload);vault.revoke(payload['grant_id']);n=len(calls);self.assertEqual(execute(payload,token).status_code,403);self.assertEqual(len(calls),n)
                self.assertNotIn(key,(data/'credential_vault'/'grants.json').read_text())
                t=preview(bearer);self.assertEqual(client.post('/api/stop',headers=auth,json={}).status_code,200);self.assertNotEqual(execute(bearer,t).status_code,200)
                print('ACTUAL pinned TLS API-key + bearer GET, strict schema, wrong pin no HTTP dispatch, no redirect/echo, DPAPI/replay/revoke/STOP passed')
            finally:server.shutdown();server.server_close();thread.join(5)
    def test_scope_rejects_reserved_port_and_secret_or_traversal(self):
        good={'grant_id':'a'*32,'port':19876,'path':'/api/data','certificate_sha256':'b'*64,'fields':{'name':'string'}}
        for change in ({'port':8784},{'path':'/api/../x'},{'path':'/api/%2e%2e'},{'fields':{'access_token':'string'}}):
            with self.assertRaises(LocalRestError):bound_scope(RestScope(**{**good,**change}))
