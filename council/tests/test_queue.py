import json
import tempfile
import time
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
# Avoid standard-library queue module collision.
from importlib.util import spec_from_file_location,module_from_spec
spec=spec_from_file_location('council_queue',Path(__file__).resolve().parents[1]/'queue.py')
q=module_from_spec(spec);spec.loader.exec_module(q)

class Queues(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.db=q.open_db(Path(self.tmp.name)/'q.sqlite')
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def t(self,id,role='developer',deps=(),scope='isolated_code',paths=('server/auth',),approval=()):
        return dict(task_id=id,title=id,owner_role=role,dependent_task_ids=list(deps),acceptance=['real test'],allowed_mutation_scope=scope,permitted_path_scope=list(paths),approval_required=list(approval))
    def evidence(self,head=None,result='pass'):
        return dict(summary='synthetic test fixture',artifact_ids=['fixture:test'],checks=[dict(check='example',result=result)],base_head=q.HEAD,candidate_head=head or q.HEAD)
    def submit(self,task,worker,head=None,result='pass'):
        q.submit(self.db,task['id'],worker,task['lease_token'],self.evidence(head,result))
    def test_dependency_and_independent_review(self):
        q.initialize(self.db,[self.t('COUNCIL-001','cto',scope='read_only'),self.t('COUNCIL-002',deps=['COUNCIL-001'])])
        self.assertIsNone(q.claim(self.db,'developer','dev01'))
        t=q.claim(self.db,'cto','cto01');self.submit(t,'cto01')
        with self.assertRaises(q.QueueError):q.review(self.db,'COUNCIL-001','cto01','tester','pass','independent?')
        with self.assertRaises(q.QueueError):q.review(self.db,'COUNCIL-001','cto02','cto','pass','same role')
        q.review(self.db,'COUNCIL-001','qa01','tester','pass','fixture verification')
        self.assertEqual(q.claim(self.db,'developer','dev01')['id'],'COUNCIL-002')
    def test_concurrency_and_overlap(self):
        q.initialize(self.db,[self.t('COUNCIL-001'),self.t('COUNCIL-002',paths=('server/auth/session',)),self.t('COUNCIL-003',paths=('client',)),self.t('COUNCIL-004',paths=('docs',)),self.t('COUNCIL-005',paths=('tests',))])
        for k,id in [(1,'COUNCIL-001'),(2,'COUNCIL-003'),(3,'COUNCIL-004')]:self.assertEqual(q.claim(self.db,'developer',f'dev0{k}')['id'],id)
        with self.assertRaises(q.QueueError):q.claim(self.db,'developer','dev04')
    def test_approval_never_claimed(self):
        q.initialize(self.db,[self.t('COUNCIL-001',approval=['owner signature'])])
        self.assertIsNone(q.claim(self.db,'developer','dev01'))
    def test_bad_scope_or_dependency(self):
        for bad in [self.t('COUNCIL-001',scope='production'),self.t('COUNCIL-001',deps=['COUNCIL-002']),self.t('COUNCIL-001',paths=('../other',)),self.t('COUNCIL-001','tester')]:
            with self.assertRaises(q.QueueError):q.initialize(self.db,[bad])
        with self.assertRaises(q.QueueError):q.initialize(self.db,[self.t('COUNCIL-001',deps=['COUNCIL-002']),self.t('COUNCIL-002',deps=['COUNCIL-001'])])
    def test_token_and_expiration(self):
        q.initialize(self.db,[self.t('COUNCIL-001')]);t=q.claim(self.db,'developer','dev01')
        with self.assertRaises(q.QueueError):q.submit(self.db,t['id'],'dev02',t['lease_token'],self.evidence())
        with self.assertRaises(q.QueueError):q.submit(self.db,t['id'],'dev01','wrong',self.evidence())
        self.db.execute("UPDATE tasks SET lease_until=? WHERE id=?",(time.time()-1,t['id']))
        with self.assertRaises(q.QueueError):self.submit(t,'dev01')
        t2=q.claim(self.db,'developer','dev02');self.assertEqual(t2['attempts'],2);self.assertNotEqual(t2['lease_token'],t['lease_token'])
        self.assertNotIn('lease_token',q.status(self.db)[0])
    def test_cannot_verify_incomplete_checks(self):
        q.initialize(self.db,[self.t('COUNCIL-001')]);t=q.claim(self.db,'developer','dev01')
        self.submit(t,'dev01',result='not_run')
        with self.assertRaises(q.QueueError):q.review(self.db,t['id'],'qa01','tester','pass','fixture')
        q.review(self.db,t['id'],'qa01','tester','fail','missing checks')
        self.assertEqual(q.status(self.db)[0]['status'],'queued')
    def test_read_only_base(self):
        q.initialize(self.db,[self.t('COUNCIL-001','tester',scope='synthetic_test')]);t=q.claim(self.db,'tester','qa01')
        with self.assertRaises(q.QueueError):self.submit(t,'qa01',head='1'*40)
    def test_designer_read_only(self):
        with self.assertRaises(q.QueueError):q.initialize(self.db,[self.t("COUNCIL-001","designer",scope="isolated_code")])
        q.initialize(self.db,[self.t("COUNCIL-001","designer",scope="read_only")])
        self.assertEqual(q.claim(self.db,"designer","ux01")["id"],"COUNCIL-001")
    def scoped(self,worker="dev01",reviewer="qa01",result="pass"):
        return dict(worker=worker,reviewer=reviewer,reviewer_role="tester",base_head=q.HEAD,candidate_head="a"*40,candidate_branch="review/fixture",scope_summary="synthetic scoped fixture",artifact_ids=["fixture:123"],checks=[dict(check="scoped unit test",result=result)],full_gates_not_run=["full build","browser"],review_notes="synthetic test-only evidence")
    def test_append_immutable_and_dependencies(self):
        q.initialize(self.db,[self.t("COUNCIL-001")])
        q.add_task(self.db,self.t("COUNCIL-002",deps=["COUNCIL-001"]))
        q.add_task(self.db,self.t("COUNCIL-003",deps=["COUNCIL-002"],approval=["owner decides"]))
        for bad in [self.t("COUNCIL-002"),self.t("COUNCIL-004",deps=["COUNCIL-999"]),self.t("COUNCIL-004",deps=["COUNCIL-004"]),self.t("COUNCIL-004",paths=["server/./auth"]),self.t("COUNCIL-004",paths=["."])]:
            with self.assertRaises(q.QueueError):q.add_task(self.db,bad)
        self.assertEqual([i["status"] for i in q.status(self.db)],["queued","queued","blocked_approval"])
        self.assertEqual(len(q.history(self.db)),3)
        with self.assertRaises(q.QueueError):q.add_task(self.db,self.t("COUNCIL-003"))
    def test_scoped_review_never_unblocks_full_gate(self):
        q.initialize(self.db,[self.t("COUNCIL-001")])
        q.add_task(self.db,self.t("COUNCIL-002",deps=["COUNCIL-001"],paths=["client"]))
        q.record_scoped_review(self.db,"COUNCIL-001",self.scoped())
        status=q.status(self.db); self.assertEqual(status[0]["status"],"scoped_verified")
        self.assertEqual(status[0]["attempts"],0)
        self.assertIn("browser",status[0]["evidence"]["full_gates_not_run"])
        self.assertFalse(q.eligible(self.db,q.load(self.db,"COUNCIL-002")))
        self.assertIsNone(q.claim(self.db,"developer","dev02"))
        with self.assertRaises(q.QueueError):q.record_scoped_review(self.db,"COUNCIL-001",self.scoped())
        self.assertEqual([e["action"] for e in q.history(self.db,"COUNCIL-001")],["created","imported_scoped_review"])
    def test_scoped_review_rejects_fake_scope(self):
        q.initialize(self.db,[self.t("COUNCIL-001"),self.t("COUNCIL-002",approval=["owner"]),self.t("COUNCIL-003",paths=["client"])])
        for bad in [self.scoped(worker="qa01"),self.scoped(result="not_run"),dict(self.scoped(),full_gates_not_run=[]),dict(self.scoped(),candidate_branch="prod")]:
            with self.assertRaises(q.QueueError):q.record_scoped_review(self.db,"COUNCIL-001",bad)
        with self.assertRaises(q.QueueError):q.record_scoped_review(self.db,"COUNCIL-002",self.scoped())
        t=q.claim(self.db,"developer","dev01")
        with self.assertRaises(q.QueueError):q.record_scoped_review(self.db,t["id"],self.scoped())
    def test_submitted_mutation_conflict_waits_review(self):
        q.initialize(self.db,[self.t("COUNCIL-001"),self.t("COUNCIL-002",paths=["server/auth/session"])])
        t=q.claim(self.db,"developer","dev01");self.submit(t,"dev01")
        self.assertIsNone(q.claim(self.db,"developer","dev02"))
        q.review(self.db,t["id"],"qa01","tester","pass","fixture evidence")
        self.assertEqual(q.claim(self.db,"developer","dev02")["id"],"COUNCIL-002")
    def test_blocked_environment_releases_lease_without_progress(self):
        q.initialize(self.db,[self.t("COUNCIL-001","cto",scope="read_only"),self.t("COUNCIL-002",deps=["COUNCIL-001"])])
        t=q.claim(self.db,"cto","cto01")
        record=dict(summary="fixture blocked",base_head=q.HEAD,candidate_head=q.HEAD,artifact_ids=["fixture"],checks=[dict(check="narrow",result="pass"),dict(check="full suite",result="not_run")],blockers=["missing runtime"],environment={"runtime":"missing"})
        with self.assertRaises(q.QueueError):q.block_claim(self.db,t["id"],"cto01","wrong",record)
        q.block_claim(self.db,t["id"],"cto01",t["lease_token"],record)
        row=q.load(self.db,t["id"]);self.assertEqual(row["status"],"blocked_environment")
        self.assertIsNone(row["lease_until"]);self.assertIsNone(row["lease_token"])
        self.assertIsNone(q.claim(self.db,"cto","cto02"));self.assertIsNone(q.claim(self.db,"developer","dev01"))
        self.assertEqual(q.history(self.db,t["id"])[-1]["action"],"blocked_environment")
    def test_resume_blocked_exact_pin_preserves_previous_evidence(self):
        q.initialize(self.db,[self.t("COUNCIL-001","cto",scope="read_only"),self.t("COUNCIL-002",deps=["COUNCIL-001"])])
        t=q.claim(self.db,"cto","cto01")
        old=dict(summary="fixture blocked",base_head=q.HEAD,candidate_head=q.HEAD,artifact_ids=["fixture"],checks=[dict(check="full suite",result="not_run")],blockers=["missing source"],environment={"source":"missing"})
        q.block_claim(self.db,t["id"],"cto01",t["lease_token"],old)
        recovery=dict(base_head=q.HEAD,source_archive_sha256="a"*64,artifact_id="fixture:snapshot",resolved=["source present"],still_unverified=["full test suite"])
        with self.assertRaises(q.QueueError):q.resume_blocked_claim(self.db,t["id"],"cto02",recovery)
        with self.assertRaises(q.QueueError):q.resume_blocked_claim(self.db,t["id"],"cto01",dict(recovery,base_head="b"*40))
        t2=q.resume_blocked_claim(self.db,t["id"],"cto01",recovery)
        self.assertEqual(t2["attempts"],2);self.assertEqual(t2["status"],"claimed")
        self.assertNotEqual(t["lease_token"],t2["lease_token"])
        self.assertEqual(t2["evidence"]["summary"],old["summary"])
        self.assertIsNone(q.claim(self.db,"developer","dev01"))
        with self.assertRaises(q.QueueError):q.resume_blocked_claim(self.db,t["id"],"cto01",recovery)
        h=q.history(self.db,t["id"])[-1]
        self.assertEqual(h["action"],"environment_recovery_claimed")
        self.assertEqual(h["details"]["previous_attempt_evidence"]["blockers"],["missing source"])
    def test_submitted_documentary_scope_review_preserves_evidence_and_dependency(self):
        q.initialize(self.db,[self.t("COUNCIL-001","ceo",scope="read_only"),self.t("COUNCIL-002",deps=["COUNCIL-001"])])
        t=q.claim(self.db,"ceo","ceo01");self.submit(t,"ceo01")
        old=q.load(self.db,"COUNCIL-001")["evidence"]
        record=dict(artifact_ids=["fixture:review"],review_notes="independent documentary scope",checks=[dict(check="document",result="pass")],full_gates_not_run=["owner signoff"])
        with self.assertRaises(q.QueueError):q.review_submitted_scope(self.db,"COUNCIL-001","ceo01","cto",record)
        q.review_submitted_scope(self.db,"COUNCIL-001","cto01","cto",record)
        item=q.load(self.db,"COUNCIL-001")
        self.assertEqual(item["status"],"scoped_verified")
        self.assertEqual(item["evidence"],old)
        self.assertFalse(q.eligible(self.db,q.load(self.db,"COUNCIL-002")))
        with self.assertRaises(q.QueueError):q.review_submitted_scope(self.db,"COUNCIL-001","cto01","cto",record)
    def test_submitted_code_scope_review_exact_paths(self):
        q.initialize(self.db,[self.t("COUNCIL-001","cto",paths=["client/App.tsx"]),self.t("COUNCIL-002",deps=["COUNCIL-001"])])
        t=q.claim(self.db,"cto","cto01");self.submit(t,"cto01",head="a"*40)
        record=dict(artifact_ids=["fixture:review"],review_notes="independent source-only scope",checks=[dict(check="diff",result="pass")],full_gates_not_run=["browser"],candidate_head="a"*40,changed_paths=["client/App.tsx"])
        for bad in (dict(record,changed_paths=["client/Other.tsx"]),dict(record,candidate_head="b"*40)):
            with self.assertRaises(q.QueueError):q.review_submitted_scope(self.db,"COUNCIL-001","qa01","tester",bad)
        q.review_submitted_scope(self.db,"COUNCIL-001","qa01","tester",record)
        self.assertEqual(q.load(self.db,"COUNCIL-001")["status"],"scoped_verified")
        self.assertFalse(q.eligible(self.db,q.load(self.db,"COUNCIL-002")))
    def test_security_role_read_only_and_exact_sec_namespace(self):
        for bad in [self.t("COUNCIL-SEC-001","security_specialist"),self.t("COUNCIL-001","security_specialist",scope="read_only")]:
            with self.assertRaises(q.QueueError):q.initialize(self.db,[bad])
        q.initialize(self.db,[self.t("COUNCIL-SEC-001","security_specialist",scope="read_only"),self.t("COUNCIL-002")])
        t=q.claim(self.db,"security_specialist","sec01")
        with self.assertRaises(q.QueueError):self.submit(t,"sec01",head="a"*40)
        self.submit(t,"sec01")
        with self.assertRaises(q.QueueError):q.claim(self.db,"developer","sec01")
        with self.assertRaises(q.QueueError):q.review(self.db,"COUNCIL-SEC-001","sec01","tester","pass","not independent")
        with self.assertRaises(q.QueueError):q.review(self.db,"COUNCIL-SEC-001","qa01","tester","pass","no full gate")
        record=dict(artifact_ids=["fixture:review"],review_notes="scope only",checks=[dict(check="synthetic",result="pass")],full_gates_not_run=["runtime isolation"])
        with self.assertRaises(q.QueueError):q.review_submitted_scope(self.db,"COUNCIL-SEC-001","sec02","security_specialist",record)
        q.review_submitted_scope(self.db,"COUNCIL-SEC-001","qa01","tester",record)
        self.assertEqual(q.load(self.db,"COUNCIL-SEC-001")["status"],"scoped_verified")
        with self.assertRaises(q.QueueError):q.claim(self.db,"cto","sec01")
    def test_security_specialist_no_review_impersonation_or_unblock(self):
        q.initialize(self.db,[self.t("COUNCIL-SEC-001","security_specialist",scope="synthetic_test"),self.t("COUNCIL-SEC-002","security_specialist",scope="synthetic_test",approval=["independent isolation proof"]),self.t("COUNCIL-002",deps=["COUNCIL-SEC-001"]),self.t("COUNCIL-003",scope="read_only",role="ceo")])
        t=q.claim(self.db,"security_specialist","sec01");self.submit(t,"sec01")
        t2=q.claim(self.db,"ceo","ceo01");self.submit(t2,"ceo01")
        with self.assertRaises(q.QueueError):q.review(self.db,"COUNCIL-003","sec01","tester","pass","identity spoof")
        record=dict(artifact_ids=["fixture:review"],review_notes="scope only",checks=[dict(check="synthetic",result="pass")],full_gates_not_run=["runtime"])
        with self.assertRaises(q.QueueError):q.review_submitted_scope(self.db,"COUNCIL-003","sec01","cto",record)
        q.review_submitted_scope(self.db,"COUNCIL-SEC-001","qa01","tester",record)
        self.assertFalse(q.eligible(self.db,q.load(self.db,"COUNCIL-002")))
        self.assertIsNone(q.claim(self.db,"security_specialist","sec01"))
        self.assertEqual(q.load(self.db,"COUNCIL-SEC-002")["status"],"blocked_approval")
    def test_security_existing_worker_cannot_relabel_and_import_cannot_approve(self):
        q.initialize(self.db,[self.t("COUNCIL-001",scope="read_only",role="cto"),self.t("COUNCIL-SEC-001","security_specialist",scope="read_only"),self.t("COUNCIL-002",paths=["client"])])
        t=q.claim(self.db,"cto","cto01");self.submit(t,"cto01")
        with self.assertRaises(q.QueueError):q.claim(self.db,"security_specialist","cto01")
        t=q.claim(self.db,"security_specialist","sec01");self.submit(t,"sec01")
        with self.assertRaises(q.QueueError):q.record_scoped_review(self.db,"COUNCIL-002",self.scoped(worker="dev01",reviewer="sec01"))
    def test_workspace_toggle_persists_and_active_lease_finishes(self):
        q.initialize(self.db,[self.t("COUNCIL-001","designer",scope="read_only"),self.t("COUNCIL-002","designer",scope="read_only"),self.t("COUNCIL-SEC-001","security_specialist",scope="read_only")])
        t=q.claim(self.db,"designer","ux01")
        q.set_role_enabled(self.db,"designer",False)
        with self.assertRaises(q.QueueError):q.claim(self.db,"designer","ux02")
        self.submit(t,"ux01")
        q.review(self.db,"COUNCIL-001","qa01","tester","pass","evidence")
        self.db.close();self.db=q.open_db(Path(self.tmp.name)/"q.sqlite")
        self.assertFalse(q.role_enabled(self.db,"designer"))
        self.assertTrue(q.role_enabled(self.db,"security_specialist"))
        q.set_role_enabled(self.db,"designer",True)
        self.assertEqual(q.claim(self.db,"designer","ux02")["id"],"COUNCIL-002")
        with self.assertRaises(q.QueueError):q.set_role_enabled(self.db,"cto",False)
    def test_workspace_project_isolation_and_adapter_state(self):
        other=q.open_db(Path(self.tmp.name)/"other.sqlite",project="other")
        try:
            q.set_role_enabled(other,"security_specialist",False)
            self.assertTrue(q.role_enabled(self.db,"security_specialist"))
            self.assertFalse(q.role_enabled(other,"security_specialist"))
            with self.assertRaises(q.QueueError):q.open_db(Path(self.tmp.name)/"other.sqlite",project="council")
            info=q.workspace_status(other)
            self.assertEqual(info["project"],"other")
            self.assertFalse(info["adapters"]["security_specialist"]["runtime"])
            self.assertIsNone(info["adapters"]["security_specialist"]["designated_target"])
        finally:other.close()
    def test_handoff_does_not_dispatch_or_expand_permission(self):
        q.initialize(self.db,[self.t("COUNCIL-001","designer",scope="read_only"),self.t("COUNCIL-SEC-001","security_specialist",scope="read_only",approval=["isolation"])])
        t=q.claim(self.db,"designer","ux01")
        q.set_role_enabled(self.db,"security_specialist",False)
        record=dict(summary="synthetic scope note",artifact_ids=["artifact:local"],next_action="independent review")
        with self.assertRaises(q.QueueError):q.handoff(self.db,t["id"],"ux01","wrong","security_specialist",record)
        with self.assertRaises(q.QueueError):q.handoff(self.db,t["id"],"ux01",t["lease_token"],"security_specialist",record)
        for bad in ["https://external.test/file","/etc/passwd","../bad","artifact:../bad"]:
            with self.assertRaises(q.QueueError):q.register_handoff_artifact(self.db,t["id"],bad)
        q.register_handoff_artifact(self.db,t["id"],"artifact:local")
        q.handoff(self.db,t["id"],"ux01",t["lease_token"],"security_specialist",record)
        e=q.history(self.db,t["id"])[-1]
        self.assertFalse(e["details"]["dispatch"])
        self.assertFalse(e["details"]["recipient_enabled"])
        self.assertEqual(q.load(self.db,"COUNCIL-SEC-001")["status"],"blocked_approval")
        self.assertEqual(q.load(self.db,t["id"])["status"],"claimed")
    def test_disabled_specialist_cannot_import_new_work(self):
        q.initialize(self.db,[self.t("COUNCIL-SEC-001","security_specialist",scope="read_only")])
        q.set_role_enabled(self.db,"security_specialist",False)
        with self.assertRaises(q.QueueError):q.claim(self.db,"security_specialist","sec01")
        record=dict(self.scoped(worker="sec01"),candidate_head=q.HEAD)
        with self.assertRaises(q.QueueError):q.record_scoped_review(self.db,"COUNCIL-SEC-001",record)
        self.assertEqual(q.load(self.db,"COUNCIL-SEC-001")["status"],"queued")
    def test_junior_requires_exact_senior_advisory_then_independent_qa(self):
        q.initialize(self.db,[self.t("COUNCIL-UX-001","junior_developer",paths=["ui/App.tsx"]),self.t("COUNCIL-002",deps=["COUNCIL-UX-001"])])
        t=q.claim(self.db,"junior_developer","junior01");self.submit(t,"junior01",head="a"*40)
        with self.assertRaises(q.QueueError):q.review(self.db,t["id"],"qa01","tester","pass","no senior")
        with self.assertRaises(q.QueueError):q.senior_review(self.db,t["id"],"junior01","a"*40,"self")
        with self.assertRaises(q.QueueError):q.senior_review(self.db,t["id"],"senior01","b"*40,"wrong head")
        q.senior_review(self.db,t["id"],"senior01","a"*40,"advisory")
        self.assertEqual(q.load(self.db,t["id"])["status"],"submitted")
        self.assertIsNone(q.claim(self.db,"developer","dev01"))
        with self.assertRaises(q.QueueError):q.review(self.db,t["id"],"senior01","tester","pass","spoof")
        record=dict(artifact_ids=["fixture:review"],review_notes="scope",checks=[dict(check="diff",result="pass")],full_gates_not_run=["browser"],candidate_head="a"*40,changed_paths=["ui/App.tsx"])
        q.review_submitted_scope(self.db,t["id"],"qa01","tester",record)
        self.assertFalse(q.eligible(self.db,q.load(self.db,"COUNCIL-002")))
    def test_designer_and_junior_cannot_switch_role(self):
        for item in [self.t("COUNCIL-SEC-001","junior_developer"),self.t("COUNCIL-UX-001","junior_developer",approval=["protected-policy"])]:
            with self.assertRaises(q.QueueError):q.initialize(self.db,[item])
        q.initialize(self.db,[self.t("COUNCIL-001","designer",scope="read_only"),self.t("COUNCIL-002")])
        t=q.claim(self.db,"designer","ux01");self.submit(t,"ux01")
        with self.assertRaises(q.QueueError):q.claim(self.db,"developer","ux01")
        with self.assertRaises(q.QueueError):q.review(self.db,t["id"],"ux01","tester","pass","switch")
    def test_no_reinit(self):
        q.initialize(self.db,[self.t('COUNCIL-001')])
        with self.assertRaises(q.QueueError):q.initialize(self.db,[self.t('COUNCIL-002')])
if __name__=='__main__':unittest.main()
