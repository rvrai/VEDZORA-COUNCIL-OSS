"""Fictional provider receipts exercise project chat gates, not real inference."""
import unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
def load(name):
    spec=spec_from_file_location("chat_test_"+name,Path(__file__).resolve().parents[1]/(name+".py"))
    m=module_from_spec(spec);spec.loader.exec_module(m);return m
launcher=load("local_launcher");chat=load("project_chat");workflow=load("workflow")
class FixtureProvider:
    def __init__(self):self.calls=[];self.fail=False;self.callback=None
    def verify_artifacts(self,cfg):pass
    def generate(self,cfg,role,scope,text,**kw):
        self.calls.append((role,scope,text))
        if self.callback:self.callback()
        if self.fail:raise RuntimeError("fixture provider failure")
        return {"provider":"local_qwen3","model":cfg["model"],"role":role,"scope":scope,
                "text":'{"ready":"ready"}' if kw["require_json"] else "Fictional proposal",
                "model_called":True,"quality_verified":False,"tools":False,"dispatch":False,"decision":"not_reviewed"}
class ChatTests(unittest.TestCase):
    def setUp(self):
        self.project=launcher.native.SYNTHETIC_PROJECT
        self.db=launcher.q.open_db(":memory:",self.project)
        self.cfg={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/fixture/runtime","archive_path":"/fixture/archive","model_path":"/fixture/model"}
        self.approval={"provider":"local_qwen3","model":self.cfg["model"],"scope":"bounded_read_only_native","reviewer":"fixture_qa","artifact_id":"artifact:provider-fixture"}
        self.provider=FixtureProvider()
        self.ctrl=launcher.LocalCouncil(self.db,"fixture-chat-start",self.cfg,self.approval,_provider=self.provider)
        self.ca={"provider":"local_qwen3","model":self.cfg["model"],"project":self.project,"scope":"bounded_public_synthetic_chat","reviewer":"fixture_qa","artifact_id":"artifact:chat-fixture","roles":{"designer":"designer"},"workflow_version":None}
        self.chat=chat.ProjectChat(self.ctrl,self.ca)
    def tearDown(self):self.db.close()
    def send(self,req="a",**kw):
        return self.chat.send(kw.get("project",self.project),"thread","designer",kw.get("scope","synthetic"),req,kw.get("text","Fictional question"))
    def test_real_persistence_and_context_with_mock_provider(self):
        self.assertEqual(self.send()["reply"],"Fictional proposal")
        self.assertEqual(self.send("b")["context_turns"],1)
        self.assertIn("Fictional question",self.provider.calls[-1][2])
        self.assertEqual(len(self.chat.history(self.project,"thread")["turns"]),2)
        with self.assertRaises(chat.ChatError):self.send("b")
        self.assertEqual(len(self.provider.calls),3)
    def test_scope_project_and_role_gate(self):
        for kw in ({"project":"public-site-demo"},{"scope":"private"},{"text":"password: fictionalSecret"}):
            with self.assertRaises(chat.ChatError):self.send(**kw)
        self.ctrl.dispatch({"action":"toggle","role":"designer","enabled":False})
        with self.assertRaises(chat.ChatError):self.send()
        self.assertEqual(len(self.provider.calls),1)
    def test_provider_failure_never_persists_reply(self):
        self.provider.fail=True
        with self.assertRaises(chat.ChatError):self.send()
        self.assertEqual(self.chat.history(self.project,"thread")["turns"],[])
        self.provider.fail=False
        self.assertEqual(self.send()["turn_index"],1)
    def test_new_version_and_changed_role_hold(self):
        self.send()
        state=workflow.get_workflow(self.db)
        workflow.publish(self.db,state["draft"]["revision"])
        with self.assertRaises(chat.ChatError):self.send("b")
        ca=dict(self.ca,workflow_version=1);new=chat.ProjectChat(self.ctrl,ca)
        self.assertEqual(new.history(self.project,"thread")["workflow_version"],None)
        with self.assertRaises(chat.ChatError):new.send(self.project,"thread","designer","synthetic","new","Question")
        self.assertEqual(new.send(self.project,"new-thread","designer","synthetic","new","Question")["workflow_version"],1)
if __name__=="__main__":unittest.main()
