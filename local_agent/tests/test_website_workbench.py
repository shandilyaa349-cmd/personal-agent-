import base64,hashlib,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.website_templates import artifact,parse_prompt,_available
from local_agent import backup,maintenance

BASE='/api/coding-workbench/websites'
PROMPT='Build a modern business website for Studio North; headline: Thoughtful design for everyday spaces; intro: Explore the studio sample collection; card: Interiors | Calm homes | Warm materials and simple layouts; card: Objects | Desk collection | Practical objects for your workspace; card: Interiors | Small spaces | Flexible ideas for compact rooms'
UPDATED='Update a light business website for Studio North; headline: Spaces for everyday life; intro: View the revised sample collection; card: Interiors | Calm homes | Warm materials and simple layouts; card: Objects | Desk collection | Practical objects for your workspace'
class WebsitePolicy(unittest.TestCase):
    def test_exact_text_escaped_unsupported_and_sample_labels(self):
        spec=parse_prompt('Create a minimal portfolio website for <b>Local studio</b>; headline: Test <script>alert</script>; intro: Literal text; card: Work | Item | <img src=x onerror=alert(1)>')
        data=artifact(spec);self.assertIn(b'&lt;script&gt;alert&lt;/script&gt;',data);self.assertNotIn(b'<img src=x',data);self.assertIn(b'default-src',data)
        self.assertTrue(parse_prompt('Build a website for Synthetic studio')['placeholders'])
        for bad in ('Open https://example.com and buy an item','Build a website for Studio; script: evil','Build a website for Studio; card: all | Title | Item','Build a website for Studio; headline: One; headline: Two'):
            with self.assertRaises(ValueError,msg=bad):parse_prompt(bad)
    def test_legacy_template_byte_identity_preserved(self):
        spec=parse_prompt(PROMPT);self.assertEqual(spec['template_version'],2);spec.pop('template_version')
        self.assertEqual(hashlib.sha256(artifact(spec)).hexdigest(),'e576320ac5bf62c197fbcdf6e040fe0a9b7add7e3744ad53bc309aacac919a43')
    def test_auth_exact_preview_stop_replay_and_no_write(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder));c=TestClient(app);self.assertEqual(c.post(BASE+'/preview',json={'prompt':PROMPT}).status_code,401)
            c.headers['Authorization']='Bearer '+app.state.engine.token
            with patch('local_agent.website_workbench._available',return_value=True):
                plan=c.post(BASE+'/preview',json={'prompt':PROMPT});self.assertEqual(plan.status_code,200,plan.text);p=plan.json();self.assertFalse(p['executed']);self.assertEqual(c.get(BASE).json()['websites'],[])
                self.assertEqual(c.post(BASE+'/approve',json={'approval_token':'wrong'}).status_code,403)
                self.assertEqual(c.post('/api/stop').status_code,200);self.assertEqual(c.post('/api/resume').status_code,200)
                self.assertEqual(c.post(BASE+'/approve',json={'approval_token':p['approval_token']}).status_code,403)
                self.assertEqual(c.get(BASE).json()['websites'],[])
    def test_without_browser_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder));c=TestClient(app);c.headers['Authorization']='Bearer '+app.state.engine.token
            with patch('local_agent.website_workbench._available',return_value=False):self.assertEqual(c.post(BASE+'/preview',json={'prompt':PROMPT}).status_code,503)

@unittest.skipUnless(_available(),'Optional installed Chromium/Playwright required')
class WebsiteActual(unittest.TestCase):
    def test_actual_mobile_unbroken_literal_overflow_repair(self):
        from playwright.sync_api import sync_playwright
        from local_agent.browser_lab import _browser_path
        import json
        prompt='Build a minimal portfolio website for '+('LongBrand'*7)+'; headline: '+('UnbrokenHeading'*7)+'; intro: Local synthetic accessibility stress; card: Work | Test | Synthetic detail'
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder));c=TestClient(app);c.headers['Authorization']='Bearer '+app.state.engine.token
            plan=c.post(BASE+'/preview',json={'prompt':prompt});self.assertEqual(plan.status_code,200,plan.text[:200]);self.assertEqual(plan.json()['spec']['template_version'],2)
            approved=c.post(BASE+'/approve',json={'approval_token':plan.json()['approval_token']});self.assertEqual(approved.status_code,200,approved.text[:200]);r=approved.json();self.assertTrue(r['browser_receipt']['responsive']);data=c.get(r['artifact_url']).content;self.assertEqual(hashlib.sha256(data).hexdigest(),r['artifact_sha256'])
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=_browser_path(),headless=True,proxy={'server':'http://127.0.0.1:1'},args=['--proxy-bypass-list=<-loopback>','--disable-background-networking'])
                try:
                    ctx=browser.new_context(viewport={'width':390,'height':844},service_workers='block',accept_downloads=False);req=[];ctx.route('**/*',lambda route:(req.append(1),route.abort()));ctx.route_web_socket('**/*',lambda ws:(req.append(1),ws.close()));page=ctx.new_page();page.set_content(data.decode())
                    measured=page.evaluate('({viewport:innerWidth,documentWidth:document.documentElement.scrollWidth,headingWidth:document.querySelector("h1").scrollWidth,headingBox:document.querySelector("h1").clientWidth})');measured['network_requests']=len(req);self.assertEqual(measured['documentWidth'],measured['viewport']);self.assertEqual(measured['headingWidth'],measured['headingBox']);self.assertEqual(measured['network_requests'],0)
                    if os.getenv('PERSONAL_AGENT_WEBSITE_QA_EVIDENCE')=='1':
                        dest=Path(__file__).resolve().parents[2]/'qa-evidence'/'v11-website';dest.mkdir(parents=True,exist_ok=True);(dest/'mobile-overflow-after.json').write_text(json.dumps(measured,indent=2));page.screenshot(path=str(dest/'mobile-overflow-after.png'),full_page=True)
                finally:browser.close()
    def test_actual_create_update_render_download_restart_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            parent=Path(folder).resolve();root=parent/'site';maintenance.initialize_disposable(root);app=create_app(root);c=TestClient(app);c.headers['Authorization']='Bearer '+app.state.engine.token
            def preview(prompt,site=None):
                body={'prompt':prompt,**({'site_id':site} if site else {})};r=c.post(BASE+'/preview',json=body);self.assertEqual(r.status_code,200,r.text[:300]);p=r.json();self.assertFalse(p['executed']);self.assertEqual(hashlib.sha256(p['exact_html'].encode()).hexdigest(),p['artifact_sha256']);return p
            def approve(p):
                r=c.post(BASE+'/approve',json={'approval_token':p['approval_token']});self.assertEqual(r.status_code,200,r.text[:300]);data=r.json();self.assertEqual(data['artifact_sha256'],p['artifact_sha256']);self.assertTrue(data['browser_receipt']['browser_rendered']);self.assertTrue(data['browser_receipt']['responsive']);self.assertEqual(data['browser_receipt']['network_requests'],0);self.assertEqual(len(data['browser_receipt']['vectors']),6);return data
            p=preview(PROMPT);first=approve(p);self.assertFalse(first['prior_requirement_mismatch']);self.assertEqual(first['revision'],1)
            self.assertEqual(c.post(BASE+'/approve',json={'approval_token':p['approval_token']}).status_code,403)
            r=c.get(first['artifact_url']);self.assertEqual(r.status_code,200);self.assertEqual(hashlib.sha256(r.content).hexdigest(),first['artifact_sha256']);self.assertIn(b'Calm homes',r.content);self.assertIn("sandbox allow-scripts",r.headers['Content-Security-Policy'])
            self.assertEqual(TestClient(app).get(first['artifact_url']).status_code,401)
            stale=preview(UPDATED,first['site_id']);current=preview(UPDATED,first['site_id']);second=approve(current);self.assertEqual(second['revision'],2);self.assertEqual(second['previous_id'],first['id']);self.assertTrue(second['prior_requirement_mismatch']);self.assertFalse(second['baseline']['requirement_match']);self.assertTrue(second['browser_receipt']['requirement_match']);self.assertEqual(second['baseline']['observed']['headline'],'Thoughtful design for everyday spaces');self.assertEqual(second['browser_receipt']['observed']['headline'],'Spaces for everyday life');self.assertEqual(c.post(BASE+'/approve',json={'approval_token':stale['approval_token']}).status_code,409)
            png=base64.b64decode(second['screenshot_png_base64']);self.assertTrue(png.startswith(b'\x89PNG\r\n\x1a\n'));self.assertEqual(hashlib.sha256(png).hexdigest(),second['browser_receipt']['screenshot_sha256'])
            if os.getenv('PERSONAL_AGENT_WEBSITE_QA_EVIDENCE')=='1':
                dest=Path(__file__).resolve().parents[2]/'qa-evidence'/'v11-website';dest.mkdir(parents=True,exist_ok=True);(dest/'actual-website.png').write_bytes(png);(dest/'verified-original-website.html').write_bytes(c.get(first['artifact_url']).content);(dest/'verified-updated-website.html').write_bytes(c.get(second['artifact_url']).content)
            fresh=create_app(root);n=TestClient(fresh);n.headers['Authorization']='Bearer '+fresh.state.engine.token;self.assertEqual(len(n.get(BASE).json()['websites']),2);self.assertEqual(hashlib.sha256(n.get(first['artifact_url']).content).hexdigest(),first['artifact_sha256'])
            archive=parent/'site.paos';report=backup.create_backup(root,archive,passphrase='synthetic-website-passphrase');restored=parent/'restore';backup.restore_backup(archive,report['sha256'],restored,passphrase='synthetic-website-passphrase');restored_app=create_app(restored);q=TestClient(restored_app);q.headers['Authorization']='Bearer '+restored_app.state.engine.token;self.assertTrue(restored_app.state.engine.stopped());self.assertEqual(len(q.get(BASE).json()['websites']),2);self.assertEqual(hashlib.sha256(q.get(second['artifact_url']).content).hexdigest(),second['artifact_sha256'])
            with fresh.state.engine.tx() as db:db.execute("UPDATE generated_websites SET artifact=? WHERE id=?",(fresh.state.engine.enc('tampered'),second['id']))
            self.assertEqual(n.get(second['artifact_url']).status_code,409)
if __name__=='__main__':unittest.main()
