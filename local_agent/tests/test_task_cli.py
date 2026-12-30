
import json,socket,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
import httpx,uvicorn
from local_agent.app import create_app
from local_agent.task_cli import token_at, LocalTaskClient

class RealTerminalClient(unittest.TestCase):
    def test_actual_cli_review_approve_file_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();app=create_app(root)
            sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32);port=sock.getsockname()[1]
            server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",proxy_headers=False,access_log=False))
            thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
            def run(*args):
                return subprocess.run([sys.executable,"-m","local_agent.task_cli","--data-dir",str(root),"--port",str(port),*args],capture_output=True,text=True,timeout=25)
            try:
                for _ in range(150):
                    if server.started:break
                    time.sleep(.1)
                self.assertTrue(server.started)
                p=run("queue-note","--title","Synthetic CLI review","--text","Synthetic command-line note")
                self.assertEqual(p.returncode,0,p.stderr);self.assertNotIn(app.state.engine.token,p.stdout)
                row=json.loads(p.stdout);rid=row["id"];digest=row["plan_hash"]
                self.assertEqual(row["state"],"awaiting_approval");self.assertEqual(list((root/"notes").glob("*.txt")),[])
                self.assertNotEqual(run("approve",rid,digest).returncode,0)
                self.assertEqual(run("approve",rid,digest,"--confirm-exact").returncode,0)
                client=LocalTaskClient(port,token_at(root))
                for _ in range(80):
                    data=client.inspect(rid)
                    if data["status"]=="completed":break
                    time.sleep(.1)
                self.assertEqual(data["status"],"completed")
                self.assertEqual(len(list((root/"notes").glob("*.txt"))),1)
                self.assertEqual(next((root/"notes").glob("*.txt")).read_text(),"Synthetic command-line note")
                self.assertEqual(run("inspect",rid).returncode,0)
                client.request("/api/stop","POST",{})
                self.assertNotEqual(run("queue-note","--title","Refused","--text","No write after STOP").returncode,0)
                self.assertEqual(len(list((root/"notes").glob("*.txt"))),1)
                with self.assertRaises(RuntimeError):LocalTaskClient(port,"a"*43).list()
                with self.assertRaises(ValueError):client.inspect("../dashboard")
            finally:server.should_exit=True;thread.join(15);sock.close();self.assertFalse(thread.is_alive())
