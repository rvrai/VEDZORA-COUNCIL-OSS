import hashlib,json,tempfile,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
from unittest.mock import patch
spec=spec_from_file_location("local_launcher",Path(__file__).resolve().parents[1]/"local_launcher.py")
l=module_from_spec(spec);spec.loader.exec_module(l)
class FakeProvider:
    def __init__(self,fail=False):self.calls=[];self.verifications=0;self.fail=fail
    def verify_artifacts(self,config):self.verifications+=1
    def generate(self,config,role,scope,text,max_tokens=128,*,require_json=True,json_schema=None):
        self.calls.append((role,scope,text,max_tokens,json_schema))
        if self.fail:raise ValueError("fictional probe failure")
        if role=="cto":answer={"ready":"ready"}
        elif "UI lead planning" in text:answer={"tasks":["layout_components"]}
        elif "Child UI review" in text:answer={"recommendations":[{"kind":"responsive","line":1,"action":"spacing","value":"16px","reason":"responsive_fit"}]}
        else:answer={"priority_ids":["UI-001"]}
        return {"provider":"local_qwen3","model":config["model"],"role":role,"scope":scope,"text":json.dumps(answer),
                "model_called":True,"quality_verified":False,"tools":False,"dispatch":False,"decision":"not_reviewed"}
class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"fixture.sqlite"
        self.db=l.q.open_db(self.path,l.native.SYNTHETIC_PROJECT)
        task={"task_id":"COUNCIL-UX-001","title":"Fictional layout","owner_role":"designer","dependent_task_ids":[],
              "acceptance":["Review only"],"allowed_mutation_scope":"read_only","permitted_path_scope":["example/ui.ts"],"approval_required":[]}
        l.q.initialize(self.db,[task]);self.t=l.q.claim(self.db,"designer","fixture_designer")
        self.ctx={"artifact_id":"artifact:fixture","source":".card { display: grid; padding: 8px; }"}
        l.q.register_handoff_artifact(self.db,self.t["id"],self.ctx["artifact_id"])
        self.registry={self.ctx["artifact_id"]:{"visibility":"synthetic","source_sha256":hashlib.sha256(self.ctx["source"].encode()).hexdigest()}}
        self.config={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/fixture/runtime","archive_path":"/fixture/archive","model_path":"/fixture/model"}
        self.approval={"provider":"local_qwen3","model":self.config["model"],"scope":"bounded_read_only_native","reviewer":"fixture_qa","artifact_id":"artifact:approval-fixture"}
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def start(self,p=None,id="fixture_boot"):return l.LocalCouncil(self.db,id,self.config,self.approval,_provider=p or FakeProvider())
    def request(self):return {"action":"review_assigned","role":"designer","task_id":self.t["id"],"worker":self.t["worker"],"lease":self.t["lease_token"],"attempt":self.t["attempts"],"context":self.ctx,"registry":self.registry}
    def test_one_foreground_start_ready_and_assigned_proposal(self):
        p=FakeProvider()
        with patch("socket.socket",side_effect=AssertionError("no networking")),patch("subprocess.Popen",side_effect=AssertionError("no process")):
            c=self.start(p);state=c.status()
            self.assertTrue(state["local_provider"]["ready_for_bounded_review"])
            self.assertTrue(state["local_provider"]["artifact_integrity_verified"]);self.assertEqual(p.verifications,1)
            self.assertTrue(all(r["desired_enabled"] for r in state["lifecycle"]["roles"].values()))
            self.assertFalse(state["original_aioncore_runtime"]);self.assertFalse(state["original_decepticon_runtime"])
            self.assertEqual(len(p.calls),1);self.assertEqual(p.calls[0][0],"cto")
            before=l.q.status(self.db);result=c.dispatch(self.request())
        self.assertEqual(len(p.calls),4);self.assertEqual(result["proposal"]["priority_ids"],["UI-001"])
        self.assertFalse(result["automatic_submit"]);self.assertEqual(before,l.q.status(self.db))
        self.assertNotIn(self.t["lease_token"],json.dumps(state))
    def test_failure_held_no_review_and_no_repeat_start(self):
        p=FakeProvider(fail=True);c=self.start(p)
        self.assertFalse(c.status()["local_provider"]["ready_for_bounded_review"])
        with self.assertRaises(l.LauncherError):c.dispatch(self.request())
        with self.assertRaises(l.LauncherError):self.start(p)
        self.assertEqual(len(p.calls),1)
    def test_toggle_off_persists_and_stale_start_denied(self):
        p=FakeProvider();c=self.start(p)
        c.dispatch({"action":"toggle","role":"designer","enabled":False})
        with self.assertRaises(Exception):c.dispatch(self.request())
        self.assertEqual(len(p.calls),1)
        c2=self.start(FakeProvider(),id="fixture_new")
        self.assertFalse(c2.status()["lifecycle"]["roles"]["designer"]["desired_enabled"])
        with self.assertRaises(l.LauncherError):c.dispatch({"action":"status"})
    def test_all_off_skips_probe_until_enable(self):
        l.q.set_role_enabled(self.db,"designer",False);l.q.set_role_enabled(self.db,"security_specialist",False)
        p=FakeProvider();c=self.start(p)
        self.assertEqual(p.calls,[]);self.assertEqual(c.status()["local_provider"]["probe_state"],"all_roles_off")
        c.dispatch({"action":"toggle","role":"designer","enabled":True})
        self.assertEqual(len(p.calls),1);self.assertTrue(c.status()["local_provider"]["ready_for_bounded_review"])
    def test_exact_request_and_private_file_controls(self):
        c=self.start()
        for r in ({"action":"run","command":"fixture"},{"action":"status","extra":1},{"action":"toggle","role":"cto","enabled":True}):
            with self.assertRaises(Exception):c.dispatch(r)
        self.path.chmod(0o600);self.assertEqual(l.private_path(str(self.path)),self.path)
        with self.assertRaises(l.LauncherError):l._open_existing_db(str(self.path),l.native.binding.PROJECT)
        checked=l._open_existing_db(str(self.path),l.native.SYNTHETIC_PROJECT);checked.close()
        alias=self.path.with_name("alias");alias.symlink_to(self.path)
        with self.assertRaises(l.LauncherError):l.private_path(str(alias))
        self.path.chmod(0o644)
        with self.assertRaises(l.LauncherError):l.private_path(str(self.path))
        with self.assertRaises(ValueError):l._json('{"action":"status","action":"toggle"}')
if __name__=="__main__":unittest.main()
