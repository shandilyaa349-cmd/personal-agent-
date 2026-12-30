from pathlib import Path
import tempfile,unittest
from types import SimpleNamespace
from local_agent import backup,maintenance
from local_agent.engine import Engine
from local_agent.sessions import SessionStore
from local_agent.project_store import ProjectStore
from local_agent.objectives import ObjectiveStore

class ObjectiveMemoryResetTests(unittest.TestCase):
    def test_disposable_backup_and_selective_cache_redaction(self):
        with tempfile.TemporaryDirectory() as directory:
            parent=Path(directory).resolve();root=parent/'disposable';root_id=maintenance.initialize_disposable(root)['root_id']
            engine=Engine(root);sessions=SessionStore(engine);projects=ProjectStore(engine);objectives=ObjectiveStore(engine,SimpleNamespace())
            pid=projects.create('Synthetic project')['id'];sid=sessions.create('Synthetic conversation')['id'];projects.link_session(pid,sid)
            mid,_=sessions.begin(sid,'Session source marker');sessions.finish(sid,mid,None,'model_unavailable')
            projects.add_memory(pid,None,'session',sid,mid);projects.add_memory(pid,'Manual source marker','manual',None,None)
            row=objectives.create('Synthetic objective',[{'id':'read','role':'memory','args':{'query':'marker'},'depends_on':[]},{'id':'note','role':'document','args':{'kind':'note','text':'Independent generated history'},'depends_on':['read']}],pid)
            rid=row['id'];objectives.approve(rid,row['plan_hash']);objectives.tick();objectives.tick()
            before=objectives.get(rid);self.assertEqual(before['status'],'completed');self.assertEqual(len(before['steps'][0]['result']['memory']),2)
            phrase='synthetic-passphrase-only';file=parent/'first.paos';receipt=backup.create_backup(root,file,passphrase=phrase);self.assertTrue(receipt['verified'])
            preview=backup.preview_selective(root,'conversations');self.assertIn('cached memory',preview['notice'])
            result=backup.confirm_selective(root,root_id,'conversations',preview['challenge']);self.assertEqual(result['redacted_cached_entries'],1)
            after=objectives.get(rid);cache=after['steps'][0]['result'];self.assertEqual(after['status'],'completed');self.assertEqual(cache['matched_count'],2);self.assertEqual(cache['redacted_cached_entries'],1);self.assertEqual(cache['memory'][0]['text'],'Manual source marker');self.assertNotIn('Session source marker',str(cache));self.assertEqual(len(projects.memory(pid)['memory']),2)
            self.assertEqual(after['steps'][1]['result'],before['steps'][1]['result'])
            file=parent/'second.paos';backup.create_backup(root,file,passphrase=phrase)
            preview=backup.preview_selective(root,'memory');result=backup.confirm_selective(root,root_id,'memory',preview['challenge']);self.assertEqual(result['redacted_cached_entries'],1)
            final=objectives.get(rid);cache=final['steps'][0]['result'];self.assertEqual(final['status'],'completed');self.assertEqual(cache['memory'],[]);self.assertEqual(cache['matched_count'],2);self.assertEqual(cache['redacted_cached_entries'],2);self.assertEqual(cache['cached_count'],0);self.assertEqual(projects.memory(pid)['memory'],[])
            self.assertEqual(final['steps'][1]['result'],before['steps'][1]['result']);self.assertEqual((root/final['steps'][1]['result']['path']).read_text(),'Independent generated history')

if __name__=='__main__':unittest.main()
