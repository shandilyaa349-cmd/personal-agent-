"""Manual real public-source acceptance. Two actual requests, real 300-second schedule."""
import argparse, datetime, json, sys, tempfile, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from local_agent.app import create_app

def wait(client,path,auth,n):
    deadline=time.monotonic()+40
    while time.monotonic()<deadline:
        r=client.get(path,headers=auth);r.raise_for_status();data=r.json()
        if len(data['checks'])>=n and data['checks'][0]['state']!='running':return data
        time.sleep(.4)
    raise RuntimeError('Expected scheduled check was not completed')

def main():
    p=argparse.ArgumentParser();p.add_argument('--confirm-public-https',action='store_true',required=True);p.add_argument('--output',required=True,type=Path);args=p.parse_args()
    if not args.confirm_public_https:raise SystemExit('Explicit exact public HTTPS consent required')
    url='https://www.iana.org/domains/reserved'
    with tempfile.TemporaryDirectory(prefix='paos-b09-') as tmp:
        root=Path(tmp);start=time.time();first=create_app(root)
        auth={'Authorization':'Bearer '+first.state.engine.token}
        with TestClient(first) as client:
            r=client.post('/api/research-watches',headers=auth,json={'title':'IANA reserved domains monitor','url':url,'interval_seconds':300,'max_runs':2});r.raise_for_status();watch=r.json();path='/api/research-watches/'+watch['id']
            assert client.get(path,headers=auth).json()['checks']==[]
            client.post(path+'/approve',headers=auth,json={'approval_hash':watch['approval_hash']}).raise_for_status()
            baseline=wait(client,path,auth,1);assert baseline['checks'][0]['state']=='completed',baseline
            assert baseline['checks'][0]['result']['change']=='baseline'
            due=datetime.datetime.fromisoformat(baseline['next_due_utc']).timestamp()
        print('First actual GET complete, scheduler stopped until wall-clock next due',flush=True)
        time.sleep(max(0,due-time.time()+1.5))
        second=create_app(root);assert second.state.engine.token==first.state.engine.token
        with TestClient(second) as client:
            final=wait(client,path,auth,2)
            assert final['state']=='completed',final
            checks=final['checks'];assert len(checks)==2 and all(check['state']=='completed' for check in checks),final
            now=checks[0]['result'];prior=checks[1]['result']['current']
            assert now['previous']['check_id']==checks[1]['id']
            assert now['previous']['raw_body_sha256']==prior['raw_body_sha256']
            assert now['current']['url']==prior['url']==url
            assert now['current']['raw_body_bytes']>0 and prior['raw_body_bytes']>0
            elapsed=(datetime.datetime.fromisoformat(checks[0]['started_at'])-datetime.datetime.fromisoformat(checks[1]['started_at'])).total_seconds();assert elapsed>=300,elapsed
            evidence={'status':'PASS','actual_public_https':True,'actual_url':url,'clock_simulated':False,'app_scheduler_reopened':True,'owner_token_logged':False,'checks_count':len(checks),'scheduled_elapsed_seconds':elapsed,'wall_seconds':round(time.time()-start,3),'comparison':now['change'],'checks':[{'sequence':check['sequence'],'started_at':check['started_at'],'finished_at':check['finished_at'],'url':check['result']['current']['url'],'sha256':check['result']['current']['raw_body_sha256'],'bytes':check['result']['current']['raw_body_bytes'],'title':check['result']['current']['title'],'excerpt_sha256':check['result']['current']['excerpt_sha256']} for check in reversed(checks)],'limitations':'Actual two public HTTPS GETs; no website account or mutation. Restarted app instance, not whole OS. If no change, change detection itself is tested with bounded synthetic content.'}
            args.output.write_text(json.dumps(evidence,indent=2),encoding='utf-8');print(json.dumps(evidence),flush=True)
if __name__=='__main__':main()
