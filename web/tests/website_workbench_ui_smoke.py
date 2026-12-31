"""Actual dashboard approval -> Chromium website -> verified HTML download."""
import hashlib,os,socket,sys,tempfile,threading,time
from pathlib import Path
import httpx,uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
with tempfile.TemporaryDirectory(prefix='personal-agent-website-ui-') as temp:
    app=create_app(Path(temp));sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32);url=f'http://127.0.0.1:{sock.getsockname()[1]}'
    service=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=sock.getsockname()[1],log_level='warning',proxy_headers=False,access_log=False));thread=threading.Thread(target=service.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    try:
        for _ in range(120):
            if service.started:break
            time.sleep(.1)
        assert service.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],headless=True)
            try:
                page=browser.new_page(viewport={'width':1440,'height':900},accept_downloads=True);page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(url+'/') else route.abort());page.goto(url)
                page.get_by_label('Local access token').fill(app.state.engine.token);page.get_by_role('button',name='Connect securely').click();page.get_by_role('heading',name='What should I do?').wait_for();page.get_by_role('button',name='Workbench',exact=True).click();panel=page.get_by_role('region',name='Original offline website workbench')
                panel.get_by_label('Website prompt').fill('Build a dark portfolio website for Synthetic Studio; headline: Original local work; intro: A sample portfolio; card: Design | Portfolio piece | Synthetic project detail; card: Research | Notes | Sample research summary')
                panel.get_by_role('button',name='Preview exact website').click();expect(panel.get_by_role('heading',name='Review exact website plan')).to_be_visible();headers={'Authorization':'Bearer '+app.state.engine.token};assert httpx.get(url+'/api/coding-workbench/websites',headers=headers,trust_env=False).json()['websites']==[]
                panel.get_by_role('button',name='Approve and verify website').click();expect(panel.get_by_role('heading',name='Verified website: Synthetic Studio')).to_be_visible(timeout=30000);expect(panel.get_by_alt_text('Actual generated website Chromium screenshot')).to_be_visible();record=httpx.get(url+'/api/coding-workbench/websites',headers=headers,trust_env=False).json()['websites'][0]
                with page.expect_download(timeout=15000) as pending:panel.get_by_role('button',name='Download verified website HTML',exact=True).click()
                download=pending.value;out=Path(temp)/'website-download.html';download.save_as(out);assert hashlib.sha256(out.read_bytes()).hexdigest()==record['artifact_sha256'];assert record['browser_receipt']['browser_rendered'] and record['browser_receipt']['network_requests']==0
                if os.getenv('PERSONAL_AGENT_WEBSITE_QA_EVIDENCE')=='1':
                    dest=root/'qa-evidence'/'v11-website';dest.mkdir(parents=True,exist_ok=True);panel.screenshot(path=str(dest/'actual-dashboard-website.png'))
                print('PASS actual dashboard: exact proposal no execution, owner approval, actual Chromium screenshot, authenticated digest-verified downloaded HTML.')
            finally:browser.close()
    finally:service.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
