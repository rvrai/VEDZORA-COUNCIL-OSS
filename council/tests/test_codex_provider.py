import tempfile, unittest, time
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
from unittest.mock import patch
spec=spec_from_file_location("provider",Path(__file__).resolve().parents[1]/"codex_provider.py")
p=module_from_spec(spec);spec.loader.exec_module(p)
b=p.binding
class TestProvider(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=b.q.open_db(Path(self.tmp.name)/"synthetic.sqlite",b.PROJECT)
        b.initialize(self.db,dict(b.APPROVAL),{"repository":b.REPO,"algorithm":"sha256","source":"fixture_repository_hash_algorithm","verified_by":"fixture_format_reviewer","artifact_id":"artifact:format-fixture"})
        self.t=b.q.claim(self.db,"designer","designer_fixture")
        b.q.register_handoff_artifact(self.db,b.TASK,"artifact:brief")
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def call(self,cfg=None,refs=None,worker=None,attempt=None):
        t=self.t
        return p.preflight(self.db,t["worker"] if worker is None else worker,t["lease_token"],
            t["attempts"] if attempt is None else attempt,["artifact:brief"] if refs is None else refs,cfg)
    def test_default_disabled(self):
        r=self.call()
        self.assertEqual(r["provider"],"disabled");self.assertFalse(r["selection_accepted"]);self.assertFalse(r["runtime_ready"])
    def test_explicit_selection_stays_inactive(self):
        before=b.q.status(self.db)
        with patch.object(b.core,"context") as forbidden:
            r=self.call(dict(p.SELECTION));forbidden.assert_not_called()
        self.assertTrue(r["selection_accepted"]);self.assertEqual(r["backend"],"aioncore_codex")
        for k in ("runtime_ready","auth_verified","effective_permissions_verified","dispatch","model_called","agent_executed"):
            self.assertIs(r[k],False)
        self.assertEqual(before,b.q.status(self.db));self.assertNotIn(self.t["lease_token"],repr(r))
    def test_config_denials(self):
        for changed in [{"runtime":True},{"deployment":"cloud"},{"auth":"api_key"},{"sandbox_required":"workspace-write"},
                        {"approval_required":"on-request"},{"mcp":True},{"owner_authorized_selection":1},
                        {"owner_authorized_selection":False},{"provider":"siwc"},{"token":"SECRET"},{"model":"unknown"},
                        {"sharing":True},{"effective_permissions_verified":True},{"prompt":"review"},
                        {"scope":"private_design"}]:
            with self.subTest(changed=changed),self.assertRaises(p.ProviderError):
                self.call(dict(p.SELECTION,**changed))
        with self.assertRaises(p.ProviderError):self.call({"provider":"openai_codex"})
    def test_wrong_lease_or_refs(self):
        for kwargs in [{"worker":"other"},{"attempt":2},{"attempt":True},{"refs":["/tmp/file"]},{"refs":["artifact:unknown"]},
                       {"refs":["artifact:brief","artifact:brief"]}]:
            with self.subTest(kwargs=kwargs),self.assertRaises(p.ProviderError):self.call(dict(p.SELECTION),**kwargs)
    def test_disabled_role_and_expired_lease(self):
        b.q.set_role_enabled(self.db,"designer",False)
        with self.assertRaises(p.ProviderError):self.call(dict(p.SELECTION))
        b.q.set_role_enabled(self.db,"designer",True)
        self.db.execute("UPDATE tasks SET lease_until=?",(time.time()-1,))
        with self.assertRaises(p.ProviderError):self.call(dict(p.SELECTION))
    def test_missing_format_receipt_holds_provider(self):
        self.db.execute("UPDATE vedzora_trial_binding SET binding=?",('{"approval":{}}',))
        with self.assertRaises(p.ProviderError):self.call(dict(p.SELECTION))
    def test_wrong_project(self):
        other=b.q.open_db(Path(self.tmp.name)/"other.sqlite","designer-synthetic")
        try:
            with self.assertRaises(p.ProviderError):
                p.preflight(other,self.t["worker"],self.t["lease_token"],self.t["attempts"],["artifact:brief"],dict(p.SELECTION))
        finally:other.close()
if __name__=="__main__":unittest.main()
