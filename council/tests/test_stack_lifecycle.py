import tempfile,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
from unittest.mock import patch
spec=spec_from_file_location("lifecycle",Path(__file__).resolve().parents[1]/"stack_lifecycle.py")
s=module_from_spec(spec);spec.loader.exec_module(s)
class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"stack.sqlite"
        self.db=s.q.open_db(self.path,"lifecycle-fixture")
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM events WHERE action='stack_startup_preflight'").fetchone()[0]
    def test_unified_default_both_held_no_launch(self):
        with patch("subprocess.Popen",side_effect=AssertionError("no process")),patch("socket.socket",side_effect=AssertionError("no network")):
            result=s.start_stack(self.db,"startup_1")
        for role in s.ROLES:
            r=result["roles"][role]
            self.assertTrue(r["desired_enabled"]);self.assertTrue(r["startup_start_requested"]);self.assertTrue(r["start_requested"])
            self.assertFalse(r["runtime_ready"]);self.assertFalse(r["dispatch"]);self.assertEqual(r["state"],"held_runtime")
        self.assertFalse(result["actual_start_attempted"]);self.assertEqual(self.count(),1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],0)
    def test_retry_idempotent_persistent_and_off(self):
        first=s.start_stack(self.db,"startup_1")
        self.assertEqual(first,s.start_stack(self.db,"startup_1"))
        self.assertEqual(self.count(),1)
        state=s.set_enabled(self.db,"startup_1","designer",False)
        self.assertFalse(state["roles"]["designer"]["desired_enabled"])
        self.assertTrue(state["roles"]["designer"]["stop_requested"])
        self.assertFalse(state["actual_stop_attempted"])
        self.db.close();self.db=s.q.open_db(self.path,"lifecycle-fixture")
        self.assertEqual(s.status(self.db,"startup_1"),state)
        self.assertEqual(s.start_stack(self.db,"startup_1"),state);self.assertEqual(self.count(),1)
        next_state=s.start_stack(self.db,"startup_2")
        self.assertFalse(next_state["roles"]["designer"]["startup_start_requested"])
        self.assertTrue(next_state["roles"]["security_specialist"]["startup_start_requested"])
        self.assertEqual(self.count(),2)
        with self.assertRaises(s.LifecycleError):s.set_enabled(self.db,"startup_1","designer",True)
        self.assertFalse(s.q.role_enabled(self.db,"designer"))
    def test_reenable_changes_desired_only(self):
        s.start_stack(self.db,"startup_1")
        s.set_enabled(self.db,"startup_1","security_specialist",False)
        r=s.set_enabled(self.db,"startup_1","security_specialist",True)
        self.assertTrue(r["roles"]["security_specialist"]["desired_enabled"])
        self.assertFalse(r["roles"]["security_specialist"]["runtime_ready"])
        self.assertFalse(r["roles"]["security_specialist"]["stop_requested"])
        self.assertEqual(self.count(),1)
    def test_invalid_preflight_no_changes(self):
        for bad in ("", "../run", "https://evil.test", 1):
            with self.assertRaises(s.LifecycleError):s.start_stack(self.db,bad)
        with self.assertRaises(s.LifecycleError):s.set_enabled(self.db,"missing","designer",False)
        with self.assertRaises(s.LifecycleError):s.status(self.db,"missing")
        self.assertEqual(self.count(),0);self.assertTrue(s.q.role_enabled(self.db,"designer"))
        s.start_stack(self.db,"startup_1")
        for role,flag in (("cto",False),("designer",1),("designer","false")):
            with self.assertRaises(s.LifecycleError):s.set_enabled(self.db,"startup_1",role,flag)
        self.assertTrue(s.q.role_enabled(self.db,"designer"))
if __name__=="__main__":unittest.main()
