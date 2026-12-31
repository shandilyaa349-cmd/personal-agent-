"""Real Chrome natural language objective, exact review, durable receipts and DOCX readback."""
import hashlib,os,socket,sys,tempfile,threading,time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
from local_agent.document_extract import docx

with tempfile.TemporaryDirectory(prefix='paos-natural-plan-ui-') as temp:
    app=create_app(Path(temp).resolve());sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32)
    url=f'http://127.0.0.1:{sock.getsockname()[1]}'
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=sock.getsockname()[1],log_level='warning',proxy_headers=False,access_log=False))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    try:
        for _ in range(120):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],headless=os.getenv('PERSONAL_AGENT_HEADED')!='1')
            page=browser.new_page(viewport={'width':1440,'height':960});page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(url+'/') else r.abort());page.goto(url)
            h={'Authorization':'Bearer '+app.state.engine.token};page.get_by_label('Local access token').fill(app.state.engine.token);page.get_by_role('button',name='Connect securely').click();page.get_by_role('heading',name='What should I do?').wait_for()
            page.get_by_label('Objective title (optional)').fill('Synthetic natural planning QA');page.get_by_label('What should the agent do?').fill('Please prepare a local checklist with exactly three items: inspect requirements, verify results, and write release notes. Then produce a summary report.')
            page.get_by_role('button',name='Preview objective plan').click();page.get_by_role('button',name='Review and approve exact plan').wait_for()
            rows=page.request.get(url+'/api/objectives',headers=h).json()['objectives'];assert len(rows)==1;row=rows[0];rid=row['id'];assert row['state']=='awaiting_approval' and row['source']=='deterministic';assert row['steps'][0]['args']['items']==['inspect requirements','verify results','write release notes']
            assert not list((Path(temp)/'artifacts').glob('*.docx'))
            page.get_by_role('button',name='Review and approve exact plan').click();page.get_by_role('button',name='Confirm exact objective').click();page.get_by_role('button',name='Inbox',exact=True).click()
            deadline=time.monotonic()+35
            while time.monotonic()<deadline:
                state=page.request.get(url+'/api/objectives/'+rid,headers=h).json()
                if state['state'] in ('completed','failed','cancelled'):break
                page.wait_for_timeout(500)
            assert state['state']=='completed',state
            receipt=state['steps'][-1]['result'];res=page.request.get(url+'/api/artifacts/'+receipt['artifact_id']+'/download',headers=h);assert res.ok;data=res.body();assert hashlib.sha256(data).hexdigest()==receipt['sha256'];text=docx(data)[0];assert all('Checklist item (not executed): '+v in text for v in ('inspect requirements','verify results','write release notes'))
            page.get_by_role('button',name='Autonomous',exact=True).click();page.get_by_role('button',name='Synthetic natural planning QA: completed').click();expect(page.get_by_label('Selected objective evidence')).to_contain_text('Completed stages: 2 / 2')
            if os.getenv('SCREENSHOT_PATH'):page.screenshot(path=os.environ['SCREENSHOT_PATH'])
            browser.close()
            print('PASS actual Chrome natural prompt -> exact approved plan -> 3 preserved checklist items -> background execution -> independently verified DOCX -> persisted result',flush=True)
    finally:
        server.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
