"""Actual loopback UI queues independent work, closes and reopens to verify receipt."""
import os,socket,sys,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
import httpx,uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
with tempfile.TemporaryDirectory(prefix='personal-agent-isolated-worker-ui-') as temp, patch('local_agent.resource_report.system_memory',return_value={'available_bytes':5*1024**3,'source':'synthetic CI admission fixture'}):
    app=create_app(Path(temp));sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32);url=f'http://127.0.0.1:{sock.getsockname()[1]}'
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=sock.getsockname()[1],log_level='warning',proxy_headers=False,access_log=False));thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    try:
        for _ in range(120):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],headless=os.getenv('PERSONAL_AGENT_HEADED')!='1')
            def connect():
                page=browser.new_page(viewport={'width':1440,'height':900});page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(url+'/') else r.abort());page.goto(url)
                page.get_by_label('Local access token').fill(app.state.engine.token);page.get_by_role('button',name='Connect securely').click();page.get_by_role('heading',name='What should I do?').wait_for();page.get_by_role('button',name='Tasks',exact=False).first.click();page.get_by_role('heading',name='Local specialist workers').wait_for();return page
            page=connect();page.get_by_label('Checklist items (one per line)').fill('Synthetic offline UI review');page.get_by_label('Worker execution mode').select_option('isolated_process');page.locator('#specialist-delay').fill('5');expect(page.locator('#specialist-delay')).to_have_value('5');page.get_by_role('button',name='Schedule local specialist job').click();expect(page.get_by_text('Local job saved. Its run history reports actual completion.',exact=True)).to_be_visible()
            headers={'Authorization':'Bearer '+app.state.engine.token};result=httpx.get(url+'/api/specialists/jobs',headers=headers,trust_env=False).json();job=result['jobs'][0];assert job['runs']==[],job
            page.close() # no UI remains connected; local service continues
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                result=httpx.get(url+'/api/specialists/jobs/'+job['id'],headers=headers,trust_env=False).json()
                if result['runs'] and result['runs'][0]['state']!='running':break
                time.sleep(.2)
            result=result['runs'][0];assert result['state']=='completed',result;receipt=result['result']['worker_receipt'];assert receipt['pid']!=os.getpid() and receipt['exact_readback'] and receipt['exit_code']==0
            page=connect();expect(page.get_by_text('Mode: Independent local process',exact=True)).to_be_visible();expect(page.get_by_text('"independent_process": true',exact=False)).to_be_visible();expect(page.get_by_text('"item": "Synthetic offline UI review"',exact=False)).to_be_visible();browser.close()
        print('PASS actual browser UI (synthetic balanced admission sample) closed before due time; independent local child completed; reopened owner UI displayed persisted exact PID/readback receipt.')
    finally:server.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
