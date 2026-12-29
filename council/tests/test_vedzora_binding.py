import json,tempfile,unittest,time
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
from unittest.mock import patch
spec=spec_from_file_location("binding",Path(__file__).resolve().parents[1]/"vedzora_binding.py")
b=module_from_spec(spec);spec.loader.exec_module(b)
# Synthetic format receipt only; does not attest actual remote repository format.
FORMAT_FIXTURE={"repository":b.REPO,"algorithm":"sha256","source":"fixture_repository_hash_algorithm",
                "verified_by":"fixture_format_reviewer","artifact_id":"artifact:format-fixture"}
class BindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=b.q.open_db(Path(self.tmp.name)/"trial.sqlite",b.PROJECT)
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def claim(self):
        b.initialize(self.db,dict(b.APPROVAL),dict(FORMAT_FIXTURE))
        t=b.q.claim(self.db,"designer","designer_fixture")
        b.q.register_handoff_artifact(self.db,b.TASK,"artifact:brief")
        return t
    def prepare(self,t,**kwargs):
        return b.prepare(self.db,t["worker"],t["lease_token"],t["attempts"],["artifact:brief"],**kwargs)
    def test_exact_pin_default_no_context_no_mutation(self):
        t=self.claim();before=b.q.status(self.db)
        with patch.object(b.core,"context") as call:
            result=self.prepare(t);call.assert_not_called()
        self.assertEqual(result["base"],b.BASE);self.assertEqual(result["source_paths"],list(b.READ_PATHS))
        self.assertFalse(result["context"]["context_verified"]);self.assertFalse(result["dispatch"])
        self.assertEqual(before,b.q.status(self.db))
        self.assertNotIn(t["lease_token"],repr(result));self.assertIsNone(b.q.claim(self.db,"junior_developer","junior_fixture"))
    def test_explicit_approval_required_and_no_reinit(self):
        for a in [None,dict(b.APPROVAL,owner_approved=1),dict(b.APPROVAL,base="0"*40),dict(b.APPROVAL,source_visibility="private"),dict(b.APPROVAL,project="other"),dict(b.APPROVAL,mode="write")]:
            with self.assertRaises(b.BindingError):b.initialize(self.db,a,dict(FORMAT_FIXTURE))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],0)
        self.claim()
        with self.assertRaises(b.BindingError):b.initialize(self.db,dict(b.APPROVAL),dict(FORMAT_FIXTURE))
    def test_generic_add_and_init_cannot_cross_pin(self):
        task=json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text())[0]
        with self.assertRaises(b.q.QueueError):b.q.initialize(self.db,[task])
        self.claim()
        with self.assertRaises(b.q.QueueError):b.q.add_task(self.db,task)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],1)
        other=b.q.open_db(Path(self.tmp.name)/"synthetic.sqlite","designer-synthetic")
        try:
            b.q.initialize(other,[task])
            self.assertEqual(b.q.load(other,task["task_id"])["base_head"],b.q.HEAD)
            with self.assertRaises(b.BindingError):b.initialize(other,dict(b.APPROVAL),dict(FORMAT_FIXTURE))
        finally:other.close()
    def test_bad_refs_and_wrong_attempt_role_base(self):
        t=self.claim()
        with patch.object(b.core,"context") as call:
            for refs in [["artifact:missing"],["artifact:brief","artifact:brief"],["/tmp/a"],["https://example.test/x"]]:
                with self.assertRaises(b.BindingError):b.prepare(self.db,t["worker"],t["lease_token"],t["attempts"],refs,enable_context=True)
            for attempt in [0,True,2]:
                with self.assertRaises(b.BindingError):b.prepare(self.db,t["worker"],t["lease_token"],attempt,["artifact:brief"],enable_context=True)
            with self.assertRaises(b.BindingError):b.prepare(self.db,"other",t["lease_token"],t["attempts"],["artifact:brief"],enable_context=True)
            self.db.execute("UPDATE tasks SET base_head=?",("0"*40,))
            with self.assertRaises(b.BindingError):self.prepare(t,enable_context=True)
            call.assert_not_called()
    def test_context_preflight_explicit_and_rechecks_role(self):
        t=self.claim();before=b.q.status(self.db)
        with patch.object(b.core,"context",return_value={"context_verified":True,"agent_executed":False,"model_called":False}) as call:
            self.assertTrue(self.prepare(t,cfg=object(),enable_context=True)["context"]["context_verified"])
            call.assert_called_once()
        self.assertEqual(before,b.q.status(self.db))
        def revoke(cfg):
            b.q.set_role_enabled(self.db,"designer",False)
            return {"context_verified":True}
        with patch.object(b.core,"context",side_effect=revoke):
            with self.assertRaises(b.BindingError):self.prepare(t,cfg=object(),enable_context=True)
    def test_reassigned_and_expired_during_context(self):
        t=self.claim()
        def expire(cfg):
            self.db.execute("UPDATE tasks SET lease_until=?",(time.time()-1,))
            return {"context_verified":True}
        with patch.object(b.core,"context",side_effect=expire):
            with self.assertRaises(b.BindingError):self.prepare(t,cfg=object(),enable_context=True)
        renewed=b.q.claim(self.db,"designer","other_designer")
        self.assertEqual(renewed["attempts"],t["attempts"]+1)
        with self.assertRaises(b.BindingError):self.prepare(t)
    def test_format_attestation_missing_invalid_or_same_worker(self):
        for fmt in [None,dict(FORMAT_FIXTURE,algorithm="sha1"),dict(FORMAT_FIXTURE,source="length"),dict(FORMAT_FIXTURE,repository="other/repo")]:
            with self.assertRaises(b.BindingError):b.initialize(self.db,dict(b.APPROVAL),fmt)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],0)
        b.initialize(self.db,dict(b.APPROVAL),dict(FORMAT_FIXTURE))
        self.assertIsNone(b.q.claim(self.db,"designer","fixture_format_reviewer"))
        self.assertIsNotNone(b.q.claim(self.db,"designer","independent_designer"))
    def test_full_read_only_submit_review_and_mixed_hash_rejection(self):
        t=self.claim()
        good={"summary":"Synthetic evidence only","artifact_ids":["artifact:brief"],
              "checks":[{"check":"fixture","result":"pass"}],"base_head":b.BASE,"candidate_head":b.BASE}
        for bad in [dict(good,candidate_head="0"*40),dict(good,candidate_head="a"*64),dict(good,base_head="0"*40)]:
            with self.assertRaises(b.q.QueueError):b.q.submit(self.db,b.TASK,t["worker"],t["lease_token"],bad)
        b.q.submit(self.db,b.TASK,t["worker"],t["lease_token"],good)
        b.q.review(self.db,b.TASK,"fixture_tester","tester","pass","Scoped read-only fixture review")
        self.assertEqual(b.q.load(self.db,b.TASK)["status"],"verified")
        self.assertEqual(b.q.load(self.db,b.TASK)["base_head"],b.BASE)
        other=b.q.open_db(Path(self.tmp.name)/"sha1.sqlite","designer-synthetic")
        try:
            task=json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text())[0]
            b.q.initialize(other,[task]);t1=b.q.claim(other,"designer","fixture_sha1")
            e=dict(good,base_head=b.q.HEAD,candidate_head=b.BASE)
            with self.assertRaises(b.q.QueueError):b.q.submit(other,t1["id"],t1["worker"],t1["lease_token"],e)
        finally:other.close()
    def test_generic_primitive_and_corrupted_injected_task_cannot_claim(self):
        tasks=json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text())
        junior=tasks[1]
        with self.assertRaises(b.q.QueueError):b.q.insert_task(self.db,junior)
        b.initialize(self.db,dict(b.APPROVAL),dict(FORMAT_FIXTURE))
        with self.assertRaises(b.q.QueueError):b.q.insert_task(self.db,junior,b.BASE)
        # Simulate corrupted/tampered DB row without code mutation.
        self.db.execute("INSERT INTO tasks(id,title,role,deps,acceptance,scope,path_scope,approval_required,branch,base_head,status) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (junior["task_id"],"Corrupt","junior_developer","[]",json.dumps(["fixture"]),"isolated_code",json.dumps(["src/example.ts"]),"[]",b.BRANCH,b.BASE,"queued"))
        self.assertIsNone(b.q.claim(self.db,"junior_developer","fixture_junior"))
        self.db.execute("UPDATE tasks SET path_scope=? WHERE id=?",(json.dumps(["src/unapproved.ts"]),b.TASK))
        self.assertIsNone(b.q.claim(self.db,"designer","fixture_designer"))
    def test_generic_direct_insert_rejects_noncanonical_base(self):
        other=b.q.open_db(Path(self.tmp.name)/"other-synthetic.sqlite","designer-synthetic")
        try:
            task=json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text())[1]
            for bad in (b.BASE,"a"*40,"a"*64,None):
                with self.assertRaises(b.q.QueueError):b.q.insert_task(other,task,bad)
            self.assertEqual(other.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],0)
            b.q.insert_task(other,task,b.q.HEAD)
            t=b.q.claim(other,"junior_developer","fixture_junior")
            self.assertEqual(t["base_head"],b.q.HEAD)
            bad_evidence={"summary":"Fixture","artifact_ids":["artifact:fixture"],"checks":[{"check":"fixture","result":"pass"}],"base_head":b.q.HEAD,"candidate_head":b.BASE}
            with self.assertRaises(b.q.QueueError):b.q.submit(other,t["id"],t["worker"],t["lease_token"],bad_evidence)
        finally:other.close()
    def test_exact_independent_blob_object_attestation(self):
        fmt=dict(FORMAT_FIXTURE,source="fixture_verified_sha256_blob_objects",ref=b.REF,base=b.BASE,
                 source_visibility="public",proofs=[dict(x) for x in b.q.VEDZORA_BLOB_PROOFS])
        self.assertTrue(b.q.vedzora_format_attested(fmt))
        for bad in [
            dict(fmt,source="length"),dict(fmt,ref="staging"),dict(fmt,base="a"*64),dict(fmt,source_visibility="private"),
            dict(fmt,proofs=[]),dict(fmt,proofs=fmt["proofs"][:1]),dict(fmt,proofs=[fmt["proofs"][0],fmt["proofs"][0]]),
            dict(fmt,proofs=[dict(fmt["proofs"][0],git_blob_sha256="a"*40),fmt["proofs"][1]]),
            dict(fmt,proofs=[dict(fmt["proofs"][0],raw_sha256="a"*64),fmt["proofs"][1]]),
            dict(fmt,proofs=[dict(fmt["proofs"][0],size=fmt["proofs"][0]["size"]+1),fmt["proofs"][1]]),
            dict(fmt,proofs=[dict(fmt["proofs"][0],path="src/other.css"),fmt["proofs"][1]]),
            dict(fmt,verified_by=""),dict(fmt,artifact_id="https://example.test")]:
            self.assertFalse(b.q.vedzora_format_attested(bad))
            with self.assertRaises(b.BindingError):b.initialize(self.db,dict(b.APPROVAL),bad)
        b.initialize(self.db,dict(b.APPROVAL),fmt)
        self.assertIsNone(b.q.claim(self.db,"designer",fmt["verified_by"]))
        t=b.q.claim(self.db,"designer","fixture_designer")
        b.q.register_handoff_artifact(self.db,t["id"],"artifact:brief")
        self.assertEqual(self.prepare(t)["base"],b.BASE)
        data={"summary":"Fictional exact proof receipt test","artifact_ids":["artifact:brief"],
              "checks":[{"check":"fixture","result":"pass"}],"base_head":b.BASE,"candidate_head":b.BASE}
        b.q.submit(self.db,b.TASK,t["worker"],t["lease_token"],data)
        b.q.review(self.db,b.TASK,"fixture_tester","tester","pass","Inert read-only fixture")
        self.assertEqual(b.q.load(self.db,b.TASK)["status"],"verified")
    def test_wrong_project_denies(self):
        t=self.claim()
        other=b.q.open_db(Path(self.tmp.name)/"other.sqlite","designer-synthetic")
        try:
            with self.assertRaises(b.BindingError):b.prepare(other,t["worker"],t["lease_token"],t["attempts"],["artifact:brief"])
        finally:other.close()
    def test_legacy_bound_ledger_cannot_fall_into_generic_queue(self):
        path=Path(self.tmp.name)/"old-fixture.sqlite"
        old=b.q.open_db(path,"old-reserved-demo")
        try:
            old.execute("CREATE TABLE vedzora_trial_binding(singleton INTEGER PRIMARY KEY, binding TEXT)")
            old.execute("INSERT INTO vedzora_trial_binding VALUES(1,'{}')")
            task=json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text())[0]
            with self.assertRaises(b.q.QueueError):b.q.initialize(old,[task])
            with self.assertRaises(b.q.QueueError):b.q.insert_task(old,task)
            self.assertIsNone(b.q.claim(old,"designer","fixture_worker"))
            self.assertEqual(old.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],0)
        finally:old.close()
        with self.assertRaises(b.q.QueueError):b.q.open_db(path,"old-reserved-demo")
        with self.assertRaises(b.q.QueueError):b.q.open_db(path,b.PROJECT)
    def test_fixture_pin_is_local_and_not_remote_attestation(self):
        import hashlib
        self.assertEqual(b.PROJECT,"public-site-demo")
        self.assertEqual(b.REPO,"example/public-site-demo")
        self.assertEqual(b.BASE,hashlib.sha256(b"Council fictional public site demo v2; not a remote commit").hexdigest())
        source={"src/styles.css":b".demo-card { padding: 1rem; }\n","README.md":b"# Fictional demo fixture\n"}
        for proof in b.q.VEDZORA_BLOB_PROOFS:
            raw=source[proof["path"]]
            self.assertEqual(proof["raw_sha256"],hashlib.sha256(raw).hexdigest())
            self.assertEqual(proof["git_blob_sha256"],hashlib.sha256(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest())
        self.assertFalse(b.q.vedzora_format_attested(dict(FORMAT_FIXTURE,source="github_repository_hash_algorithm")))
        with self.assertRaises(b.BindingError): b.initialize(self.db,dict(b.APPROVAL),dict(FORMAT_FIXTURE,source="github_repository_hash_algorithm"))
if __name__=="__main__":unittest.main()
