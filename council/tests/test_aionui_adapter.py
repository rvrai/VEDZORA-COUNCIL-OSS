import unittest,tempfile,json
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
spec=spec_from_file_location("adapter",Path(__file__).resolve().parents[1]/"aionui_adapter.py")
a=module_from_spec(spec);spec.loader.exec_module(a)
class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=a.q.open_db(Path(self.tmp.name)/"synthetic.sqlite",a.PROJECT)
        a.q.initialize(self.db,json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text()))
        self.t=a.q.claim(self.db,"designer","fixture_designer")
        a.q.register_handoff_artifact(self.db,self.t["id"],"artifact:wireframe")
        self.config={"mode":"mock","live_runtime":False}
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def prepare(self,config=None,refs=None,worker=None,token=None):
        return a.prepare(self.db,self.t["id"],worker or self.t["worker"],token or self.t["lease_token"],refs or ["artifact:wireframe"],config)
    def test_default_and_live_rejected(self):
        for c in [None,{"mode":"live","live_runtime":True},{"mode":"mock","live_runtime":True},{"mode":"mock","live_runtime":0},{"mode":"mock","live_runtime":False,"endpoint":"https://example.test"}]:
            with self.assertRaises(a.AdapterError):self.prepare(c)
    def test_deterministic_mock_never_changes_task(self):
        before=a.q.status(self.db);e=self.prepare(self.config);result=a.mock_result(e)
        self.assertEqual(result,a.mock_result(e));self.assertEqual(result["decision"],"not_reviewed");self.assertFalse(result["runtime"])
        self.assertTrue(all(c["result"]=="not_run" for c in result["checks"]))
        self.assertEqual(before,a.q.status(self.db));self.assertNotIn("lease_token",e);self.assertNotIn("worker",e)
    def test_bad_lease_and_disabled_role(self):
        with self.assertRaises(a.AdapterError):self.prepare(self.config,token="wrong")
        with self.assertRaises(a.AdapterError):self.prepare(self.config,worker="other")
        a.q.set_role_enabled(self.db,"designer",False)
        with self.assertRaises(a.AdapterError):self.prepare(self.config)
    def test_opaque_and_registered_refs(self):
        for ref in ["https://example.test","/etc/passwd","artifact:unregistered","artifact:../invalid",{}]:
            with self.assertRaises(a.AdapterError):self.prepare(self.config,refs=[ref])
    def test_result_rejects_extra_content_or_real_mode(self):
        e=self.prepare(self.config)
        for bad in [dict(e,runtime=True),dict(e,mode="live"),dict(e,content="data"),dict(e,artifact_ids=["https://example.test"]),dict(e,project="other")]:
            with self.assertRaises(a.AdapterError):a.mock_result(bad)
    def test_non_ux_designer_task_rejected_before_emission(self):
        db=a.q.open_db(Path(self.tmp.name)/"nonux.sqlite",a.PROJECT)
        try:
            a.q.initialize(db,[{"task_id":"COUNCIL-001","title":"fixture","owner_role":"designer","dependent_task_ids":[],"acceptance":["fictional"],"allowed_mutation_scope":"read_only","permitted_path_scope":["example/ui.ts"],"approval_required":[]}])
            t=a.q.claim(db,"designer","fixture_designer")
            a.q.register_handoff_artifact(db,t["id"],"artifact:wireframe")
            with self.assertRaises(a.AdapterError):a.prepare(db,t["id"],t["worker"],t["lease_token"],["artifact:wireframe"],self.config)
        finally:db.close()
    def test_actual_other_project_denied(self):
        db=a.q.open_db(Path(self.tmp.name)/"other.sqlite","other")
        try:
            with self.assertRaises(a.AdapterError):a.prepare(db,"COUNCIL-UX-001","fixture_designer","token",["artifact:wireframe"],self.config)
        finally:db.close()
if __name__=="__main__":unittest.main()
