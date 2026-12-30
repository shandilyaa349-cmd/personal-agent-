import asyncio,json,os,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.model_stream import model_stream

class StreamTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.app=create_app(Path(self.temp.name));self.client=TestClient(self.app)
        self.headers={'Authorization':'Bearer '+self.app.state.engine.token}
        self.sid=self.client.post('/api/sessions',headers=self.headers,json={'title':'Streaming test'}).json()['id']
        self.path='/api/sessions/'+self.sid
    def parse(self,response):
        return [(part.splitlines()[0][7:],json.loads(part.splitlines()[1][6:])) for part in response.text.strip().split('\n\n')]
    def test_stream_success_and_auth(self):
        self.assertEqual(self.client.post(self.path+'/stream',json={'text':'Hello'}).status_code,401)
        async def fake(*args):yield 'Hello ';yield 'there'
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':'local'}),patch('local_agent.app.model_stream',fake):
            r=self.client.post(self.path+'/stream',headers=self.headers,json={'text':'Say hello'})
        events=self.parse(r);self.assertEqual([e[0] for e in events],['start','delta','delta','done'])
        self.assertEqual(events[-1][1]['assistant']['text'],'Hello there')
        self.assertEqual(len(self.client.get(self.path,headers=self.headers).json()['messages']),2)
        self.assertEqual(self.client.get('/api/dashboard',headers=self.headers).json()['tasks'],[])
    def test_no_model(self):
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':''}):
            r=self.client.post(self.path+'/stream',headers=self.headers,json={'text':'Hello'})
        result=self.parse(r)[-1][1];self.assertIsNone(result['assistant']);self.assertEqual(result['model_status'],'model_unavailable')
    def test_stop_resume_latched_and_compatibility(self):
        entered=threading.Event();released=threading.Event();results=[]
        async def fake(*args):
            entered.set()
            while not released.is_set():await asyncio.sleep(.05)
            yield 'Late reply'
        def run():results.append(self.client.post(self.path+'/stream',headers=self.headers,json={'text':'Hello'}))
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':'local'}),patch('local_agent.app.model_stream',fake):
            t=threading.Thread(target=run);t.start()
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.client.post(self.path+'/messages',headers=self.headers,json={'text':'Duplicate'}).status_code,409)
                self.client.post('/api/stop',headers=self.headers);self.client.post('/api/resume',headers=self.headers)
            finally:released.set();t.join(8)
            self.assertFalse(t.is_alive())
        result=self.parse(results[0])[-1][1];self.assertIsNone(result['assistant']);self.assertEqual(result['model_status'],'interrupted')
    def test_explicit_cancel_and_incomplete_result(self):
        entered=threading.Event();released=threading.Event();results=[]
        async def fake(*args):
            yield 'Partial '
            entered.set()
            while not released.is_set():await asyncio.sleep(.05)
            yield 'late'
        def run():results.append(self.client.post(self.path+'/stream',headers=self.headers,json={'text':'Hello'}))
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_MODEL':'','PERSONAL_AGENT_OLLAMA_MODEL':'local'}),patch('local_agent.app.model_stream',fake):
            t=threading.Thread(target=run);t.start()
            try:
                self.assertTrue(entered.wait(5))
                self.assertTrue(self.client.post(self.path+'/cancel',headers=self.headers).json()['cancelled'])
            finally:released.set();t.join(8)
        result=self.parse(results[0])[-1][1]
        self.assertEqual(result['model_status'],'cancelled');self.assertIsNone(result['assistant'])
        self.assertEqual(len(self.client.get(self.path,headers=self.headers).json()['messages']),1)
    def test_llama_protocol_fixture(self):
        keyfile=Path(self.temp.name)/'synthetic-key';keyfile.write_text('x'*40)
        async def run():
            def handler(request):
                self.assertEqual(str(request.url),'http://127.0.0.1:18081/v1/chat/completions')
                self.assertEqual(request.headers['Authorization'],'Bearer '+'x'*40)
                return httpx.Response(200,content=b'data: {"choices":[{"delta":{"content":"One"}}]}\n\ndata: [DONE]\n\n')
            return [v async for v in model_stream('llama.cpp','local','Hello',httpx.MockTransport(handler))]
        with patch.dict(os.environ,{'PERSONAL_AGENT_LLAMA_API_KEY_FILE':str(keyfile),'PERSONAL_AGENT_STREAM_LLAMA_PORT':'18081'}):
            self.assertEqual(asyncio.run(run()),['One'])
    def test_adapter_real_protocol_fixture(self):
        async def run():
            def handler(request):
                self.assertEqual(str(request.url),'http://127.0.0.1:11434/api/generate')
                self.assertTrue(json.loads(request.content)['stream'])
                return httpx.Response(200,content=b'{"response":"One ","done":false}\n{"response":"two","done":true}\n')
            return [v async for v in model_stream('ollama','local','Hello',httpx.MockTransport(handler))]
        self.assertEqual(asyncio.run(run()),['One ','two'])

if __name__=='__main__':unittest.main()
