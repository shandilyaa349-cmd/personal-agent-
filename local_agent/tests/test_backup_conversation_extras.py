import tempfile
import unittest
from pathlib import Path
from local_agent import backup,maintenance
from local_agent.engine import Engine
from local_agent.sessions import SessionStore

class ConversationBackupTests(unittest.TestCase):
    def test_new_conversation_tables_restore_and_selective_clear(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent=Path(temporary).resolve();root=parent/"disposable";root_id=maintenance.initialize_disposable(root)["root_id"]
            engine=Engine(root);sessions=SessionStore(engine)
            task=engine.submit("workspace create: notes/context.md\nSynthetic context",None);engine.approve(task["id"])
            sid=sessions.create("Synthetic source")["id"]
            mid,_=sessions.begin(sid,"Original synthetic message");sessions.finish(sid,mid,None,"model_unavailable")
            branch=sessions.branch(sid,mid,"Persisted edited draft")["id"]
            sessions.update_inbox(branch,True,["Review"],"follow_up")
            preview=sessions.preview_attachment(sid,"notes/context.md")
            attachment=sessions.attach(sid,preview["path"],preview["approval_token"])
            mid,_=sessions.begin(sid,"Analyze synthetic reference",attachment["id"]);sessions.finish(sid,mid,None,"model_unavailable")
            path=parent/"backup.paos";phrase="synthetic-passphrase-only"
            receipt=backup.create_backup(root,path,passphrase=phrase)
            restored=parent/"restored";backup.restore_backup(path,receipt["sha256"],restored,passphrase=phrase)
            restored_store=SessionStore(Engine(restored))
            self.assertEqual(restored_store.get(branch)["draft_text"],"Persisted edited draft")
            self.assertTrue(restored_store.get(branch)["pinned"])
            self.assertEqual(restored_store.get(sid)["attachments"][0]["content"],"Synthetic context")
            self.assertEqual(restored_store.get(sid)["messages"][-1]["attachment_id"],attachment["id"])
            review=backup.preview_selective(root,"conversations")
            backup.confirm_selective(root,root_id,"conversations",review["challenge"])
            with engine.tx() as c:
                for table in ("chat_session_meta","chat_attachments","chat_message_attachments","chat_sessions","chat_messages"):
                    self.assertEqual(c.execute(f"SELECT count(*) FROM {table}").fetchone()[0],0)
            self.assertTrue((root/"workspace"/"notes"/"context.md").is_file())

if __name__=="__main__":unittest.main()
