"""Owner-reviewed, versioned, exact generated offline websites."""
from __future__ import annotations
import base64,hashlib,json,re,secrets,time,uuid,difflib
from fastapi import Depends,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field
from cryptography.fernet import Fernet
from .website_templates import artifact,validate_spec,parse_prompt,accept,verify_receipt,csp,observed_spec,_available

MAX_WEBSITES=40
ID=re.compile('[0-9a-f]{32}')

class PreviewRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    prompt:str=Field(min_length=1,max_length=3000)
    site_id:str|None=Field(default=None,pattern='^[a-f0-9]{32}$')
class ApprovalRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    approval_token:str=Field(min_length=1,max_length=80)


def verify_record(row,key,previous=None):
    ident,site,revision,prior,packed_spec,packed_artifact,sha,packed_result,created=row
    if not isinstance(ident,str) or not ID.fullmatch(ident) or not isinstance(site,str) or not ID.fullmatch(site) or type(revision) is not int or not 1<=revision<=MAX_WEBSITES or (prior is not None and (not isinstance(prior,str) or not ID.fullmatch(prior))):raise ValueError('Website identity mismatch')
    if not all(isinstance(v,bytes) and 0<len(v)<250000 for v in (packed_spec,packed_artifact,packed_result)):raise ValueError('Website record bound exceeded')
    crypto=Fernet(key);spec=validate_spec(json.loads(crypto.decrypt(packed_spec)));data=crypto.decrypt(packed_artifact);result=json.loads(crypto.decrypt(packed_result))
    if data!=artifact(spec) or hashlib.sha256(data).hexdigest()!=sha or result.get('artifact_sha256')!=sha or result.get('artifact_bytes')!=len(data) or result.get('id')!=ident or result.get('site_id')!=site or result.get('revision')!=revision or result.get('previous_id')!=prior or result.get('artifact_url')!='/api/coding-workbench/websites/'+ident+'/artifact' or result.get('spec')!=spec or result.get('status')!='verified_offline_website':raise ValueError('Generated website integrity mismatch')
    verify_receipt(spec,data,result['browser_receipt'])
    if result['browser_receipt'].get('screenshot_sha256') is None:raise ValueError('Missing actual screenshot receipt')
    if revision==1:
        if prior is not None or result.get('baseline') is not None or result.get('prior_requirement_mismatch') is not False:raise ValueError('Website root lineage mismatch')
    else:
        if previous is None or previous[0]!=prior or previous[1]!=site or previous[2]!=revision-1:raise ValueError('Website revision lineage mismatch')
        previous_spec=validate_spec(json.loads(crypto.decrypt(previous[4])));previous_data=crypto.decrypt(previous[5]);verify_receipt(previous_spec,previous_data,result['baseline'],spec)
        if result.get('prior_requirement_mismatch')!=(observed_spec(previous_spec)!=observed_spec(spec)) or not result['prior_requirement_mismatch']:raise ValueError('Website baseline receipt mismatch')
    return result,data


class WebsiteWorkflows:
    def __init__(self,worker):
        self.worker=worker;self.engine=worker.engine;self.pending={}
        with self.engine.tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS generated_websites(id TEXT PRIMARY KEY,site_id TEXT NOT NULL,revision INTEGER NOT NULL,previous_id TEXT,spec BLOB NOT NULL,artifact BLOB NOT NULL,sha256 TEXT NOT NULL,result BLOB NOT NULL,created_at REAL NOT NULL,UNIQUE(site_id,revision))''')
    def invalidate(self):
        with self.worker.lock:self.pending.clear()
    def _row(self,c,ident):
        row=c.execute('SELECT * FROM generated_websites WHERE id=?',(ident,)).fetchone()
        if row is None:raise HTTPException(404,'Unknown website revision')
        return tuple(row)
    def _verify(self,c,row):
        previous=self._row(c,row[3]) if row[3] else None
        return verify_record(row,self.engine.key_material,previous)
    def _head(self,c,site):
        row=c.execute('SELECT * FROM generated_websites WHERE site_id=? ORDER BY revision DESC LIMIT 1',(site,)).fetchone()
        if not row:raise HTTPException(404,'Unknown generated website')
        return tuple(row)
    def preview(self,req):
        try:spec=parse_prompt(req.prompt)
        except ValueError as e:raise HTTPException(422,str(e)) from None
        if not _available():raise HTTPException(503,'Local Chromium and optional Playwright are required for website verification')
        with self.worker.lock:
            self.worker._active();old=None;olddata=b'';rev=1;site=req.site_id or uuid.uuid4().hex
            with self.engine.tx() as c:
                if c.execute('SELECT COUNT(*) FROM generated_websites').fetchone()[0]>=MAX_WEBSITES:raise HTTPException(409,'Generated website storage limit reached')
                if req.site_id:
                    old=self._head(c,site);record,olddata=self._verify(c,old);rev=old[2]+1
                    if observed_spec(record['spec'])==observed_spec(spec):raise HTTPException(409,'No website requirement changed; existing revision preserved')
            data=artifact(spec);digest=hashlib.sha256(data).hexdigest();now=time.monotonic();self.pending={k:v for k,v in self.pending.items() if v['until']>now}
            if len(self.pending)>=24:raise HTTPException(429,'Too many pending website approvals')
            token=secrets.token_urlsafe(32);self.pending[token]={'site':site,'previous':old[0] if old else None,'revision':rev,'spec':spec,'sha256':digest,'until':now+90}
            return {'site_id':site,'revision':rev,'previous_id':old[0] if old else None,'spec':spec,'artifact_sha256':digest,'artifact_bytes':len(data),'exact_html':data.decode('utf-8'),'approved_diff':''.join(difflib.unified_diff(olddata.decode().splitlines(True),data.decode().splitlines(True),fromfile='previous.html',tofile='website.html')),'approval_token':token,'expires_seconds':90,'executed':False,'scope':'bounded original offline website; no external services','steps':(['render prior registered site and compare with requested requirements'] if old else [])+['render exact approved HTML','test search, category and reset behavior on actual Chromium','verify data, responsive geometry and no network','save immutable offline artifact and receipt']}
    def approve(self,token):
        with self.worker.lock:
            self.worker._active();plan=self.pending.pop(token,None)
            if not plan or plan['until']<=time.monotonic():raise HTTPException(403,'Missing, expired or used website approval')
            old=None;baseline=None;spec=plan['spec'];data=artifact(spec);sha=hashlib.sha256(data).hexdigest()
            if sha!=plan['sha256']:raise ValueError('Approved website changed')
            with self.engine.tx() as c:
                if c.execute('SELECT COUNT(*) FROM generated_websites').fetchone()[0]>=MAX_WEBSITES:raise HTTPException(409,'Generated website storage limit reached')
                if plan['previous']:
                    old=self._head(c,plan['site'])
                    if old[0]!=plan['previous'] or old[2]+1!=plan['revision']:raise HTTPException(409,'Website version changed; review a fresh plan')
                    record,olddata=self._verify(c,old)
            if old:
                baseline,_=accept(record['spec'],olddata,self.worker._active,desired=spec)
                if baseline['requirement_match']:raise ValueError('Requested requirement mismatch was not observed')
            receipt,image=accept(spec,data,self.worker._active,capture=True)
            if not receipt['requirement_match'] or image is None:raise ValueError('Final website acceptance failed')
            ident=uuid.uuid4().hex;site=plan['site'];revision=plan['revision'];prior=plan['previous']
            result={'id':ident,'site_id':site,'revision':revision,'previous_id':prior,'spec':spec,'artifact_sha256':sha,'artifact_bytes':len(data),'artifact_url':'/api/coding-workbench/websites/'+ident+'/artifact','status':'verified_offline_website','browser_receipt':receipt,'baseline':baseline,'prior_requirement_mismatch':baseline is not None,'scope':'bounded offline website; no network, publication, real submissions or arbitrary code'}
            self.worker._active()
            with self.engine.tx() as c:
                if self.engine._stopped(c):raise HTTPException(423,'Emergency STOP active')
                packed=(ident,site,revision,prior,self.engine.enc(json.dumps(spec,ensure_ascii=False)),self.engine.enc(data.decode()),sha,self.engine.enc(json.dumps(result,ensure_ascii=False)),time.time())
                c.execute('INSERT INTO generated_websites VALUES (?,?,?,?,?,?,?,?,?)',packed);self._verify(c,self._row(c,ident))
            return {**result,'screenshot_png_base64':base64.b64encode(image).decode()}
    def listing(self):
        with self.engine.tx() as c:
            rows=[tuple(r) for r in c.execute('SELECT * FROM generated_websites ORDER BY created_at DESC LIMIT 41')]
            if len(rows)>MAX_WEBSITES:raise ValueError('Website storage cap exceeded')
            return {'websites':[self._verify(c,row)[0] for row in rows]}
    def download(self,ident):
        if not ID.fullmatch(ident):raise HTTPException(404,'Unknown website revision')
        with self.engine.tx() as c:result,data=self._verify(c,self._row(c,ident))
        return Response(data,media_type='text/html',headers={'Content-Security-Policy':csp(result['spec'])+'; sandbox allow-scripts','X-Content-Type-Options':'nosniff','Content-Disposition':'attachment; filename="verified-offline-website.html"'})


def install_website_routes(app,worker,auth):
    routes=WebsiteWorkflows(worker);deps=[Depends(auth)]
    def checked(fn,*args):
        try:return fn(*args)
        except HTTPException:raise
        except Exception:raise HTTPException(409,'Bounded website workflow did not complete or verify.') from None
    @app.post('/api/coding-workbench/websites/preview',dependencies=deps)
    def preview(req:PreviewRequest):return checked(routes.preview,req)
    @app.post('/api/coding-workbench/websites/approve',dependencies=deps)
    def approve(req:ApprovalRequest):return checked(routes.approve,req.approval_token)
    @app.get('/api/coding-workbench/websites',dependencies=deps)
    def listing():return checked(routes.listing)
    @app.get('/api/coding-workbench/websites/{ident}/artifact',dependencies=deps)
    def download(ident:str):return checked(routes.download,ident)
    return routes
