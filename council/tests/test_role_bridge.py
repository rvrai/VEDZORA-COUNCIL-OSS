import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
from importlib.util import spec_from_file_location,module_from_spec
sp=spec_from_file_location("bridge",Path(__file__).resolve().parents[1]/"role_bridge.py");b=module_from_spec(sp);sp.loader.exec_module(b)
class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=b.q.open_db(Path(self.tmp.name)/"demo.sqlite",b.PROJECT)
        b.q.initialize(self.db,json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text()))
        self.cfg={"mode":"source_only","runtime":False}
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def claim(self,role):
        t=b.q.claim(self.db,role,"fixture_"+role);b.q.register_handoff_artifact(self.db,t["id"],"artifact:report");return t
    def report(self,role):
        return {"kind":"design_handoff" if role=="designer" else "trust_boundary_review","origin":"operator_source_only","upstream_ref":b.PIN[role],"artifact_ids":["artifact:report"]}
    def record(self,t,role,report=None,config=None,token=None):
        return b.submit_source_handoff(self.db,t["id"],t["worker"],token or t["lease_token"],role,report or self.report(role),config)
    def test_preflight_presence_never_live_or_path(self):
        with patch.object(b.shutil,"which",return_value="/synthetic/private/path") as mock:
            r=b.preflight()
        self.assertEqual(mock.call_count,7)
        self.assertTrue(all(not x["runtime_ready"] and not x["verified_runtime"] for x in r.values()))
        self.assertNotIn("/synthetic/private/path",json.dumps(r))
    def test_actual_designer_and_security_handoffs(self):
        for role in ("designer","security_specialist"):
            t=self.claim(role);before=b.q.status(self.db);r=self.record(t,role,config=self.cfg)
            self.assertTrue(r["recorded"]);self.assertFalse(r["runtime"]);self.assertFalse(r["dispatch"]);self.assertEqual(r["decision"],"not_reviewed")
            self.assertEqual(before,b.q.status(self.db))
            e=b.q.history(self.db,t["id"])[-1]
            self.assertEqual(e["action"],"handoff");self.assertEqual(e["details"]["to_role"],"tester");self.assertFalse(e["details"]["dispatch"])
            self.assertEqual(e["details"]["record"]["artifact_ids"],["artifact:report"])
    def test_default_and_live_denied(self):
        t=self.claim("designer")
        for c in (None,{"mode":"live","runtime":True},{"mode":"source_only","runtime":True},{"mode":"source_only","runtime":0}):
            with self.assertRaises(b.BridgeError):self.record(t,"designer",config=c)
    def test_lease_and_scope(self):
        t=self.claim("designer")
        with self.assertRaises(b.BridgeError):self.record(t,"designer",config=self.cfg,token="wrong")
        with self.assertRaises(b.BridgeError):self.record(t,"security_specialist",config=self.cfg)
        b.q.set_role_enabled(self.db,"designer",False)
        with self.assertRaises(b.BridgeError):self.record(t,"designer",config=self.cfg)
    def test_toggle_race_rechecked_inside_handoff_transaction(self):
        t=self.claim("designer");original=b.q.handoff
        def toggle_then_record(*args,**kwargs):
            b.q.set_role_enabled(self.db,"designer",False)
            return original(*args,**kwargs)
        with patch.object(b.q,"handoff",side_effect=toggle_then_record):
            with self.assertRaises(b.q.QueueError):self.record(t,"designer",config=self.cfg)
        self.assertFalse(any(e["action"]=="handoff" for e in b.q.history(self.db,t["id"])))
        # Ordinary existing lease completion remains allowed, opt-in bridge differs.
        original(self.db,t["id"],t["worker"],t["lease_token"],"tester",{"summary":"fixture","artifact_ids":["artifact:report"],"next_action":"review"})
        self.assertEqual(b.q.history(self.db,t["id"])[-1]["action"],"handoff")
    def test_reject_raw_runtime_or_wrong_refs(self):
        t=self.claim("security_specialist");r=self.report("security_specialist")
        for bad in (dict(r,origin="live_runtime"),dict(r,kind="exploit"),dict(r,content="raw"),dict(r,upstream_ref="bad"),dict(r,artifact_ids=["https://example.test"]),dict(r,artifact_ids=["artifact:report","artifact:report"])):
            with self.assertRaises(b.BridgeError):self.record(t,"security_specialist",bad,self.cfg)
        with self.assertRaises(b.q.QueueError):self.record(t,"security_specialist",dict(r,artifact_ids=["artifact:unregistered"]),self.cfg)
        self.assertEqual(b.q.load(self.db,"COUNCIL-SEC-002")["status"],"blocked_approval")
if __name__=="__main__":unittest.main()
