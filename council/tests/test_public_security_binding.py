import hashlib,json,tempfile,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
spec=spec_from_file_location("native_stack_public",Path(__file__).resolve().parents[1]/"native_stack.py")
n=module_from_spec(spec);spec.loader.exec_module(n);b=n.binding
FMT={"repository":b.REPO,"algorithm":"sha256","source":"fixture_verified_sha256_blob_objects","verified_by":"fixture_format_reviewer",
     "artifact_id":"artifact:format-fixture","ref":b.REF,"base":b.BASE,"source_visibility":"public",
     "proofs":[dict(x) for x in n.q.VEDZORA_BLOB_PROOFS]}
class PublicSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=n.q.open_db(Path(self.tmp.name)/"fixture.sqlite",b.PROJECT)
        self.ctx={"artifact_id":"artifact:review-fixture","source":"node.innerHTML = content"}
        self.grant={"visibility":"approved_public","source_sha256":hashlib.sha256(self.ctx["source"].encode()).hexdigest(),
                    "source_path":b.SEC_PATH,"repository":b.REPO,"ref":b.REF,"base":b.BASE}
        self.config={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/fixture/runtime","archive_path":"/fixture/archive","model_path":"/fixture/model"}
        self.approval={"provider":"local_qwen3","model":self.config["model"],"scope":"bounded_read_only_native","reviewer":"fixture_qa","artifact_id":"artifact:approval-fixture"}
        self.calls=[]
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def claim_both(self):
        b.initialize(self.db,dict(b.APPROVAL),FMT,security_approval=dict(b.SECURITY_APPROVAL))
        d=n.q.claim(self.db,"designer","fixture_designer")
        s=n.q.claim(self.db,"security_specialist","fixture_security")
        n.q.register_handoff_artifact(self.db,s["id"],self.ctx["artifact_id"])
        return d,s
    def provider(self):
        answers=[{"children":[["unsafe_html_render"]]},{"findings":[{"category":"unsafe_html_render","line":1,"severity":"medium","confidence":"unverified"}]},
                 {"accepted":["FIND-001"],"needs_human_review":[]}]
        def call(config,role,scope,prompt,*,max_tokens,require_json):
            self.calls.append((role,scope))
            return {"provider":"local_qwen3","model":self.config["model"],"role":role,"scope":scope,"text":json.dumps(answers.pop(0)),
                    "model_called":True,"quality_verified":False,"tools":False,"dispatch":False,"decision":"not_reviewed"}
        return call
    def stack(self):return n.NativeStack(self.db,"boot_fixture",self.config,self.provider(),self.approval)
    def review(self,stack,t,grant=None,worker=None,attempt=None,role="security_specialist"):
        return stack.review_assigned(role,t["id"],worker or t["worker"],t["lease_token"],t["attempts"] if attempt is None else attempt,
              self.ctx,{self.ctx["artifact_id"]:self.grant if grant is None else grant})
    def test_both_claim_and_submit_exact_read_only(self):
        d,s=self.claim_both()
        self.assertEqual(d["id"],b.TASK);self.assertEqual(s["id"],b.SEC_TASK)
        self.assertEqual(s["base_head"],b.BASE);self.assertEqual(n.q.load(self.db,s["id"])["scope"],"read_only")
        for t in (d,s):
            evidence={"summary":"Fictional read-only fixture","artifact_ids":["artifact:fixture"],"checks":[{"check":"fixture","result":"pass"}],"base_head":b.BASE,"candidate_head":b.BASE}
            with self.assertRaises(n.q.QueueError):n.q.submit(self.db,t["id"],t["worker"],t["lease_token"],dict(evidence,candidate_head="a"*64))
            n.q.submit(self.db,t["id"],t["worker"],t["lease_token"],evidence)
        n.q.review(self.db,d["id"],"fixture_test1","tester","pass","Fixture")
        with self.assertRaises(n.q.QueueError):n.q.review(self.db,s["id"],"fixture_test2","tester","pass","No full clearance")
        n.q.review_submitted_scope(self.db,s["id"],"fixture_test2","tester",{"artifact_ids":["artifact:fixture"],"review_notes":"Fixture scoped review","checks":[{"check":"fixture","result":"pass"}],"full_gates_not_run":["deployed verification"]})
        self.assertEqual(n.q.load(self.db,s["id"])["status"],"scoped_verified")
    def test_additive_security_migration_preserves_designer_claim(self):
        b.initialize(self.db,dict(b.APPROVAL),FMT)
        d=n.q.claim(self.db,"designer","fixture_designer")
        before=dict(n.q.load(self.db,d["id"]))
        self.assertIsNone(n.q.claim(self.db,"security_specialist","fixture_security"))
        with self.assertRaises(b.BindingError):b.enable_security(self.db,dict(b.SECURITY_APPROVAL,source_path="src/other.mjs"))
        b.enable_security(self.db,dict(b.SECURITY_APPROVAL))
        self.assertEqual(before,dict(n.q.load(self.db,d["id"])))
        with self.assertRaises(b.BindingError):b.enable_security(self.db,dict(b.SECURITY_APPROVAL))
        self.assertIsNone(n.q.claim(self.db,"security_specialist",FMT["verified_by"]))
        self.assertEqual(n.q.claim(self.db,"security_specialist","fixture_security")["id"],b.SEC_TASK)
    def test_native_public_security_guard_and_hierarchy(self):
        d,s=self.claim_both();stack=self.stack()
        before=n.q.status(self.db)
        result=self.review(stack,s)
        self.assertEqual(result["source_path"],b.SEC_PATH);self.assertEqual(result["proposal"]["lead_accepted"],["FIND-001"])
        self.assertEqual(self.calls,[("security_specialist","public")]*3)
        self.assertEqual(before,n.q.status(self.db));self.assertFalse(result["implementation_authorized"])
        self.assertFalse(result["automatic_submit"])
    def test_cross_role_path_scope_lease_worker_and_off_denied(self):
        d,s=self.claim_both();stack=self.stack()
        for grant in (dict(self.grant,source_path="src/page.js"),dict(self.grant,ref="staging"),
                      dict(self.grant,base="a"*64),dict(self.grant,repository="other/repo"),dict(self.grant,visibility="synthetic")):
            with self.assertRaises(Exception):self.review(stack,s,grant)
        with self.assertRaises(n.NativeStackError):self.review(stack,s,worker=d["worker"])
        with self.assertRaises(n.NativeStackError):self.review(stack,s,attempt=2)
        with self.assertRaises(n.NativeStackError):self.review(stack,d)
        n.lifecycle.set_enabled(self.db,"boot_fixture","security_specialist",False)
        with self.assertRaises(n.NativeStackError):self.review(stack,s)
        self.assertEqual(self.calls,[])
    def test_generic_edit_and_scope_tamper_denied(self):
        d,s=self.claim_both()
        task={"task_id":"COUNCIL-SEC-102","title":"Edit","owner_role":"developer","dependent_task_ids":[],"acceptance":["Fixture"],"allowed_mutation_scope":"isolated_code","permitted_path_scope":["src/format.js"],"approval_required":[]}
        with self.assertRaises(n.q.QueueError):n.q.insert_task(self.db,task)
        self.db.execute("UPDATE tasks SET path_scope=? WHERE id=?",(json.dumps(["src/page.js"]),s["id"]))
        stack=self.stack()
        with self.assertRaises(n.NativeStackError):self.review(stack,s)
        self.assertEqual(self.calls,[])
if __name__=="__main__":unittest.main()
