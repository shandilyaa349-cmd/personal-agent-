"""Live classic Notepad: exact new process only, opt-in physical Windows."""
import base64, hashlib,json,os,sys,tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.native_notepad import Manager, Empty, Plan, Approve, Return
from fastapi import HTTPException
from pydantic import ValidationError
from types import SimpleNamespace

class NotepadPolicy(unittest.TestCase):
 def test_exact_launch_rejects_unreviewed_expired_stopped_or_foreign_request(self):
  e=SimpleNamespace(stopped=lambda:False); m=Manager(e)
  with self.assertRaises(ValidationError):Empty.model_validate({"path":"notepad.exe","hwnd":123})
  with self.assertRaises(ValidationError):Plan.model_validate({"observation_nonce":"abc","action":"launch","text":"x"})
  with self.assertRaises(ValidationError):Return.model_validate({"token":"abc","confirm_discard":False})
  with self.assertRaises(HTTPException) as error:m.start(Approve(token="not-approved"))
  self.assertEqual(error.exception.status_code,403)
  pending=m.preview();m.launch=(pending["token"],0)
  with self.assertRaises(HTTPException) as error:m.start(Approve(token=pending["token"]))
  self.assertEqual(error.exception.status_code,403)
  e.stopped=lambda:True
  with self.assertRaises(HTTPException) as error:m.preview()
  self.assertEqual(error.exception.status_code,423)

@unittest.skipUnless(sys.platform=='win32' and os.getenv('PERSONAL_AGENT_NATIVE_NOTEPAD_LIVE')=='1','Native Windows Notepad opt-in required')
class ActualNotepad(unittest.TestCase):
 def test_live_new_notepad_pointer_unicode_scroll_lease_stop(self):
  with tempfile.TemporaryDirectory() as data:
   app=create_app(Path(data))
   with TestClient(app) as c:
    h={'Authorization':'Bearer '+app.state.engine.token};prefix='/api/native-notepad'
    def req(method,path,body=None,code=200,auth=True):
     response=c.request(method,prefix+path,json=body,headers=h if auth else {});self.assertEqual(response.status_code,code,response.text[:400]);return response.json()
    req('POST','/preview',{},401,False)
    req('POST','/start',{'token':'forged'},403)
    launch=req('POST','/preview',{});self.assertIn('close discards draft',launch['scope'])
    obs=req('POST','/start',{'token':launch['token']});sid=obs['session_id'];route='/'+sid; records=[]
    def capture(label,obs):
     png=base64.b64decode(obs['screenshot_png_base64']);self.assertEqual(hashlib.sha256(png).hexdigest(),obs['screenshot_sha256']);self.assertEqual(obs['control_tree'][0]['accessibility']['role_id'],42);self.assertTrue(png.startswith(b'\x89PNG'))
     row={k:v for k,v in obs.items() if k not in ('screenshot_png_base64','session_id','observation_nonce','text')};row['text_first_line']=obs['text'].splitlines()[0];row['label']=label;records.append(row)
     if os.getenv('PERSONAL_AGENT_NATIVE_EVIDENCE_DIR'):Path(os.environ['PERSONAL_AGENT_NATIVE_EVIDENCE_DIR'],label+'.png').write_bytes(png)
    capture('notepad-initial',obs)
    req('POST','/start',{'token':launch['token']},403)
    def action(name,**fields):
     nonlocal obs
     plan=req('POST',route+'/plan',{'observation_nonce':obs['observation_nonce'],'action':name,**fields});obs=req('POST',route+'/execute',{'token':plan['token']});self.assertTrue(obs['verified_readback']);req('POST',route+'/execute',{'token':plan['token']},403);return obs
    action('click');self.assertNotEqual(obs['selection'],0);capture('notepad-click',obs)
    action('type',text='Synthetic Notepad नमस्ते');self.assertEqual(obs['text'].splitlines()[0],'Synthetic Notepad नमस्ते');capture('notepad-type',obs)
    before=obs['first_visible_line'];action('scroll',lines=4);self.assertGreater(obs['first_visible_line'],before);capture('notepad-scroll',obs)
    plan=req('POST',route+'/plan',{'observation_nonce':obs['observation_nonce'],'action':'scroll','lines':-2})
    lease=req('POST',route+'/takeover',{});req('POST',route+'/observe',{},423);req('POST',route+'/execute',{'token':plan['token']},423)
    req('POST',route+'/return',{'token':lease['token'],'confirm_discard':False},400)
    obs=req('POST',route+'/return',{'token':lease['token'],'confirm_discard':True});self.assertEqual(obs['text'].splitlines()[0],'Disposable Notepad line 1');capture('notepad-return',obs)
    req('POST',route+'/execute',{'token':plan['token']},403)
    if os.getenv('PERSONAL_AGENT_NATIVE_EVIDENCE_DIR'):Path(os.environ['PERSONAL_AGENT_NATIVE_EVIDENCE_DIR'],'notepad-receipts.json').write_text(json.dumps({'scope':'fresh owned classic Notepad, synthetic data','records':records,'manual_lease':True,'physical_human_input':False},indent=2,ensure_ascii=True))
    stop=c.post('/api/stop',headers=h);self.assertEqual(stop.status_code,200,stop.text[:400]);req('POST',route+'/observe',{},423)
    self.assertTrue(req('DELETE',route)['closed'])
