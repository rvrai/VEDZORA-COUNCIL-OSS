import hashlib,json,tempfile,time,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
from unittest.mock import patch
spec=spec_from_file_location("native_stack",Path(__file__).resolve().parents[1]/"native_stack.py")
n=module_from_spec(spec);spec.loader.exec_module(n)
class StackTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=n.q.open_db(Path(self.tmp.name)/"fixture.sqlite",n.SYNTHETIC_PROJECT)
        tasks=[]
        for role,task_id in (("designer","COUNCIL-UX-001"),("security_specialist","COUNCIL-SEC-001")):
            tasks.append({"task_id":task_id,"title":"Fictional fixture","owner_role":role,"dependent_task_ids":[],
                          "acceptance":["Review only"],"allowed_mutation_scope":"read_only","permitted_path_scope":["example/ui.ts"],"approval_required":[]})
        n.q.initialize(self.db,tasks)
        self.config={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/fixture/runtime","archive_path":"/fixture/archive","model_path":"/fixture/model"}
        self.approval={"provider":"local_qwen3","model":self.config["model"],"scope":"bounded_read_only_native","reviewer":"fixture_qa","artifact_id":"artifact:approval-fixture"}
        self.ctx={"artifact_id":"artifact:source-fixture","source":"button label and focus\nnode.innerHTML = content"}
        self.registry={self.ctx["artifact_id"]:{"visibility":"synthetic","source_sha256":hashlib.sha256(self.ctx["source"].encode()).hexdigest()}}
        self.t={}
        for role in n.ROLES:
            t=n.q.claim(self.db,role,role+"_fixture")
            n.q.register_handoff_artifact(self.db,t["id"],self.ctx["artifact_id"]);self.t[role]=t
        self.calls=[];self.schemas=[]
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def fake(self,outputs,hook=None):
        def f(config,role,scope,prompt,*,max_tokens,require_json,json_schema=None):
            self.calls.append((role,scope,prompt,max_tokens));self.schemas.append(json_schema)
            self.assertEqual(config,self.config);self.assertTrue(require_json);self.assertLessEqual(max_tokens,240)
            if hook:hook()
            return {"provider":"local_qwen3","model":self.config["model"],"role":role,"scope":scope,
                    "text":json.dumps(outputs.pop(0)),"model_called":True,"quality_verified":False,"tools":False,"dispatch":False,"decision":"not_reviewed"}
        return f
    def stack(self,answers,hook=None,startup="boot_fixture"):
        return n.NativeStack(self.db,startup,self.config,self.fake(answers,hook),self.approval)
    def review(self,stack,role="designer",**kw):
        t=self.t[role]
        return stack.review_assigned(role,t["id"],kw.get("worker",t["worker"]),t["lease_token"],kw.get("attempt",t["attempts"]),
                                     kw.get("context",self.ctx),kw.get("registry",self.registry),observer=kw.get("observer"))
    def ui_answers(self):
        return [{"tasks":["accessibility"]},{"recommendations":[{"kind":"accessibility","line":1,"action":"focus","value":"visible_outline","reason":"keyboard_navigation"}]},{"priority_ids":["UI-001"]}]
    def security_answers(self):
        return [{"children":[["unsafe_html_render"]]},{"findings":[{"category":"unsafe_html_render","line":2,"severity":"medium","confidence":"unverified"}]},{"accepted":["FIND-001"],"needs_human_review":[]}]
    def test_single_startup_and_both_role_hierarchies(self):
        answers=self.ui_answers()+self.security_answers()
        stack=self.stack(answers)
        self.assertEqual(self.calls,[]);start=stack.status()
        self.assertFalse(start["provider_runtime_verified_at_startup"]);self.assertFalse(start["original_aioncore_runtime"])
        self.assertTrue(all(r["desired_enabled"] for r in start["lifecycle"]["roles"].values()))
        before=n.q.status(self.db)
        with patch("socket.socket",side_effect=AssertionError("network")),patch("subprocess.Popen",side_effect=AssertionError("process")):
            ui=self.review(stack);sec=self.review(stack,"security_specialist")
        self.assertEqual(len(self.calls),6)
        self.assertTrue(all(type(x) is dict for x in self.schemas[:3]));self.assertEqual(self.schemas[3:],[None,None,None])
        self.assertEqual(self.schemas[1]["properties"]["recommendations"]["maxItems"],3)
        self.assertEqual(ui["proposal"]["priority_ids"],["UI-001"]);self.assertEqual(sec["proposal"]["lead_accepted"],["FIND-001"])
        self.assertEqual([r["model_called_reported"] for r in ui["provider_receipts"]],[True]*3)
        self.assertEqual(before,n.q.status(self.db))
        self.assertFalse(ui["implementation_authorized"]);self.assertFalse(sec["automatic_submit"])
        self.assertFalse(sec["original_upstream_runtime"])
    def test_disabled_stale_or_wrong_lease_never_calls(self):
        stack=self.stack(self.ui_answers())
        for kw in ({"worker":"other"},{"attempt":2},{"attempt":True}):
            with self.assertRaises(n.NativeStackError):self.review(stack,**kw)
        n.lifecycle.set_enabled(self.db,"boot_fixture","designer",False)
        with self.assertRaises(n.NativeStackError):self.review(stack)
        n.lifecycle.set_enabled(self.db,"boot_fixture","designer",True)
        self.stack([],startup="boot_new")
        with self.assertRaises(n.NativeStackError):self.review(stack)
        self.assertEqual(self.calls,[])
    def test_revoked_during_provider_stops_after_first_call(self):
        def revoke():n.lifecycle.set_enabled(self.db,"boot_fixture","designer",False)
        stack=self.stack(self.ui_answers(),revoke)
        with self.assertRaises(n.NativeStackError):self.review(stack)
        self.assertEqual(len(self.calls),1)
    def test_unregistered_wrong_visibility_or_digest_never_calls(self):
        stack=self.stack(self.ui_answers())
        for reg in ({},{"artifact:source-fixture":{"visibility":"approved_public","source_sha256":self.registry["artifact:source-fixture"]["source_sha256"]}},
                    {"artifact:source-fixture":{"visibility":"synthetic","source_sha256":"0"*64}}):
            with self.assertRaises(Exception):self.review(stack,registry=reg)
        self.db.execute("DELETE FROM handoff_artifacts")
        with self.assertRaises(n.NativeStackError):self.review(stack)
        self.assertEqual(self.calls,[])
    def test_wrong_receipt_and_unapproved_provider(self):
        def invalid(*a,**kw):return {"text":"{}","tools":True}
        stack=n.NativeStack(self.db,"boot_fixture",self.config,invalid,self.approval)
        with self.assertRaises(n.NativeStackError):self.review(stack)
        for cfg,approval in ((dict(self.config,tools=True),self.approval),(self.config,dict(self.approval,scope="write"))):
            with self.assertRaises(n.NativeStackError):n.NativeStack(self.db,"bad",cfg,invalid,approval)


    def test_observer_actual_stages_and_validated_handoff_only(self):
        events=[];stack=self.stack(self.ui_answers()+self.security_answers())
        before=n.q.status(self.db)
        ui=self.review(stack,observer=events.append)
        sec=self.review(stack,"security_specialist",observer=events.append)
        self.assertEqual(before,n.q.status(self.db));self.assertEqual(len(self.calls),6)
        expected=[("lead_plan","provider_start"),("lead_plan","provider_return"),
                  ("child_review","provider_start"),("child_review","provider_return"),
                  ("lead_synthesis","provider_start"),("lead_synthesis","provider_return"),
                  ("lead_synthesis","proposal_validated")]
        for offset,role in ((0,"designer"),(7,"security_specialist")):
            group=events[offset:offset+7]
            self.assertEqual([(x["stage"],x["event"]) for x in group],expected)
            self.assertEqual([x["ordinal"] for x in group],[1,1,2,2,3,3,3])
            self.assertTrue(all(x["role"]==role and x["task"]==self.t[role]["id"] for x in group))
            self.assertEqual(group[-1]["model_called_reported"],True)
        self.assertEqual(events[6]["validated"],{"children":[{"id":"DESIGN-01","focus":"accessibility","recommendation_ids":["UI-001"]}],"priority_ids":["UI-001"]})
        self.assertEqual(events[13]["validated"]["children"][0]["categories"],["unsafe_html_render"])
        self.assertEqual(events[13]["validated"]["lead_accepted"],["FIND-001"])
        raw=repr(events)
        for prohibited in (self.ctx["source"],self.ctx["artifact_id"],self.t["designer"]["lease_token"],self.config["runtime_dir"],self.approval["reviewer"]):
            self.assertNotIn(prohibited,raw)
        self.assertNotIn("trace",ui);self.assertNotIn("trace",sec)
    def test_observer_fail_and_validation_hold_no_fabricated_proposal(self):
        events=[]
        def failure(*a,**kw):raise RuntimeError("private exception")
        stack=n.NativeStack(self.db,"boot_fixture",self.config,failure,self.approval)
        with self.assertRaises(n.NativeStackError):self.review(stack,observer=events.append)
        self.assertEqual([x["event"] for x in events],["provider_start","provider_fail"])
        self.assertTrue(events[-1]["provider_invoked"]);self.assertNotIn("private exception",repr(events))
        events.clear()
        stack=self.stack([{"tasks":["invalid"]}],startup="boot_2")
        with self.assertRaises(n.NativeStackError):self.review(stack,observer=events.append)
        self.assertEqual([x["event"] for x in events],["provider_start","provider_return","review_held"])
        self.assertFalse(any(x["event"]=="proposal_validated" for x in events))
    def test_observer_no_preflight_denied_events_and_revocation(self):
        events=[];stack=self.stack(self.ui_answers())
        with self.assertRaises(n.NativeStackError):self.review(stack,worker="other",observer=events.append)
        self.assertEqual(events,[]);self.assertEqual(self.calls,[])
        def observer(event):
            events.append(event)
            if event["event"]=="provider_start":n.lifecycle.set_enabled(self.db,"boot_fixture","designer",False)
        with self.assertRaises(n.NativeStackError):self.review(stack,observer=observer)
        self.assertEqual(self.calls,[])
        self.assertEqual([x["event"] for x in events],["provider_start","provider_fail"])
        self.assertFalse(events[-1]["provider_invoked"])
    def test_observer_fault_cannot_change_review_decision(self):
        stack=self.stack(self.ui_answers())
        def broken(event):raise RuntimeError("UI unavailable")
        result=self.review(stack,observer=broken)
        self.assertEqual(result["proposal"]["priority_ids"],["UI-001"])
        self.assertEqual(len(self.calls),3)
    def test_zero_model_call_has_no_fake_agent_activity(self):
        stack=self.stack([])
        context=dict(self.ctx,source="unrelated sample")
        registry={context["artifact_id"]:{"visibility":"synthetic","source_sha256":hashlib.sha256(context["source"].encode()).hexdigest()}}
        events=[]
        result=self.review(stack,context=context,registry=registry,observer=events.append)
        self.assertEqual(result["proposal"]["model_calls"],0)
        self.assertEqual(events,[]);self.assertEqual(self.calls,[])
if __name__=="__main__":unittest.main()
