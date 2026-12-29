import hashlib,http.client,json,tempfile,threading,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
spec=spec_from_file_location("private_web",Path(__file__).resolve().parents[1]/"private_web.py")
w=module_from_spec(spec);spec.loader.exec_module(w)
TOKEN="fixture-private-token-not-real-01234567890"
class FakeProvider:
    def __init__(self):self.calls=[]
    def verify_artifacts(self,config):pass
    def generate(self,config,role,scope,prompt,*,max_tokens,require_json,json_schema=None):
        self.calls.append((role,scope))
        if not require_json:result="Fixture proposal text"
        elif role=="cto":result={"ready":"ready"}
        elif "UI lead planning" in prompt:result={"tasks":["layout_components"]}
        elif "Child UI review" in prompt:result={"recommendations":[{"kind":"responsive","line":1,"action":"spacing","value":"16px","reason":"responsive_fit"}]}
        else:result={"priority_ids":["UI-001"]}
        return {"provider":"local_qwen3","model":config["model"],"role":role,"scope":scope,"text":json.dumps(result) if require_json else result,"model_called":True,"quality_verified":False,"tools":False,"dispatch":False,"decision":"not_reviewed"}
class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.ready=threading.Event();self.provider=FakeProvider()
        self.project=w.launcher.native.SYNTHETIC_PROJECT
        def run():
            q=w.launcher.q;db=q.open_db(Path(self.tmp.name)/"fixture.sqlite",self.project)
            task={"task_id":"COUNCIL-UX-001","title":"PRIVATE TITLE","owner_role":"designer","dependent_task_ids":[],
                  "acceptance":["Fixture"],"allowed_mutation_scope":"read_only","permitted_path_scope":["example/ui.ts"],"approval_required":[]}
            q.initialize(db,[task]);t=q.claim(db,"designer","PRIVATE_WORKER")
            ctx={"artifact_id":"artifact:fixture","source":".card { display: grid; padding: 8px; }"}
            q.register_handoff_artifact(db,t["id"],ctx["artifact_id"])
            registry={ctx["artifact_id"]:{"visibility":"synthetic","source_sha256":hashlib.sha256(ctx["source"].encode()).hexdigest()}}
            config={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/private/runtime","archive_path":"/private/archive","model_path":"/private/model"}
            approval={"provider":"local_qwen3","model":config["model"],"scope":"bounded_read_only_native","reviewer":"fixture_qa","artifact_id":"artifact:approval-fixture"}
            c=w.launcher.LocalCouncil(db,"fixture_start",config,approval,_provider=self.provider)
            self.secret=t["lease_token"]
            req={"action":"review_assigned","role":"designer","task_id":t["id"],"worker":t["worker"],"lease":t["lease_token"],"attempt":t["attempts"],"context":ctx,"registry":registry}
            self.real_project=w.launcher.native.binding.PROJECT
            real_db=q.open_db(Path(self.tmp.name)/"real-fixture.sqlite",self.real_project)
            binding=w.launcher.native.binding
            fmt={"repository":binding.REPO,"algorithm":"sha256","source":"fixture_verified_sha256_blob_objects","verified_by":"fixture_format_reviewer",
                 "artifact_id":"artifact:format-fixture","ref":binding.REF,"base":binding.BASE,"source_visibility":"public",
                 "proofs":[dict(x) for x in q.VEDZORA_BLOB_PROOFS]}
            binding.initialize(real_db,dict(binding.APPROVAL),fmt,security_approval=dict(binding.SECURITY_APPROVAL))
            real_controller=w.launcher.LocalCouncil(real_db,"real_fixture_start",config,approval,_provider=FakeProvider())
            chat_module=w._load_module("project_chat")
            chat_approval={"provider":"local_qwen3","model":config["model"],"project":self.project,
                "scope":"bounded_public_synthetic_chat","reviewer":"fixture_qa","artifact_id":"artifact:chat-fixture",
                "roles":{"designer":"designer"},"workflow_version":None}
            chat=chat_module.ProjectChat(c,chat_approval)
            self.server=w.PrivateWeb(0,{self.project:c,self.real_project:real_controller},self.project,TOKEN,{self.project:req},{self.project:chat})
            self.ready.set()
            try:self.server.serve_forever(poll_interval=.05)
            finally:self.server.server_close();db.close();real_db.close()
        self.thread=threading.Thread(target=run);self.thread.start();self.assertTrue(self.ready.wait(5))
    def tearDown(self):
        self.server.shutdown();self.thread.join(5);self.tmp.cleanup()
    def req(self,path,body=None,*,token=TOKEN,project=None,origin=None,host=None,extra=None):
        c=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=5)
        headers={}
        if token is not None:headers["X-Council-Token"]=token
        if project is not None:headers["X-Council-Project"]=project
        if origin is not None:headers["Origin"]=origin
        if host is not None:headers["Host"]=host
        if body is not None:
            headers["Content-Type"]="application/json";body=json.dumps(body) if type(body) is dict else body
        if extra:headers.update(extra)
        try:
            c.request("GET" if body is None else "POST",path,body=body,headers=headers)
            r=c.getresponse();raw=r.read();return r.status,raw,r.headers
        finally:c.close()
    def test_actual_state_and_private_projection(self):
        status,body,headers=self.req("/api/projects")
        self.assertEqual(status,200);self.assertEqual(set(json.loads(body)["projects"]),{self.project,self.real_project})
        status,body,headers=self.req("/api/state",project=self.project)
        self.assertEqual(status,200);s=json.loads(body);self.assertEqual(s["tasks"][0]["id"],"COUNCIL-UX-001")
        self.assertTrue(s["local_provider"]["ready_for_bounded_review"]);self.assertTrue(s["prepared_review_available"])
        for private in (self.secret,TOKEN,"PRIVATE_WORKER","PRIVATE TITLE","/private/runtime","source_text"):
            self.assertNotIn(private.encode(),body)
        self.assertEqual(headers["Cache-Control"],"no-store")
    def test_auth_origin_host_project_and_arbitrary_request_denied(self):
        for token,project,host in ((None,self.project,None),("wrong",self.project,None),(TOKEN,"other",None),(TOKEN,self.project,"evil.test")):
            self.assertIn(self.req("/api/state",token=token,project=project,host=host)[0],(403,))
        self.assertEqual(self.req("/api/toggle",{"role":"designer","enabled":False},project=self.project)[0],403)
        self.assertEqual(self.req("/api/toggle",{"role":"designer","enabled":False},project=self.project,origin="http://evil.test")[0],403)
        self.assertEqual(self.req("/api/review",{"action":"review_assigned","lease":"fake"},project=self.project,origin=self.server.origin)[0],409)
        self.assertEqual(len(self.provider.calls),1)
    def test_prepared_actual_proposal_once_without_browser_lease(self):
        code,body,_=self.req("/api/review",{"action":"run_prepared_review"},project=self.project,origin=self.server.origin)
        self.assertEqual(code,200);r=json.loads(body);self.assertEqual(r["proposal"]["priority_ids"],["UI-001"])
        self.assertFalse(r["automatic_submit"]);self.assertEqual(len(self.provider.calls),4)
        for secret in (self.secret,TOKEN,"PRIVATE_WORKER","/private/runtime",".card {"):
            self.assertNotIn(secret.encode(),body)
        self.assertEqual(self.req("/api/review",{"action":"run_prepared_review"},project=self.project,origin=self.server.origin)[0],409)
        state=json.loads(self.req("/api/state",project=self.project)[1]);self.assertEqual(state["last_proposal"],r)
        self.assertEqual(state["tasks"][0]["status"],"claimed");self.assertFalse(state["prepared_review_available"])
        trace=[e for e in state["activity"] if e["action"]=="native_provider_start"]
        self.assertEqual([e["stage"] for e in trace],["lead_plan","child_review","lead_synthesis"])
        self.assertTrue(any(e["action"]=="native_proposal_validated" for e in state["activity"]))
    def test_real_toggle_and_role_off_hold(self):
        code,body,_=self.req("/api/toggle",{"role":"designer","enabled":False},project=self.project,origin=self.server.origin)
        self.assertEqual(code,200);self.assertFalse(json.loads(body)["specialists"]["designer"]["desired_enabled"])
        self.assertEqual(self.req("/api/review",{"action":"run_prepared_review"},project=self.project,origin=self.server.origin)[0],409)
        self.assertEqual(len(self.provider.calls),1)
    def test_project_ledgers_and_prepared_reviews_isolated(self):
        real=json.loads(self.req("/api/state",project=self.real_project)[1])
        self.assertEqual({t["id"] for t in real["tasks"]},{"COUNCIL-UX-101","COUNCIL-SEC-101"})
        self.assertFalse(real["prepared_review_available"])
        self.assertEqual(self.req("/api/review",{"action":"run_prepared_review"},project=self.real_project,origin=self.server.origin)[0],409)
        self.req("/api/toggle",{"role":"designer","enabled":False},project=self.project,origin=self.server.origin)
        synth=json.loads(self.req("/api/state",project=self.project)[1])
        real=json.loads(self.req("/api/state",project=self.real_project)[1])
        self.assertFalse(synth["specialists"]["designer"]["desired_enabled"])
        self.assertTrue(real["specialists"]["designer"]["desired_enabled"])
        self.assertIsNone(real["last_proposal"])
    def test_workflow_actual_save_publish_and_project_isolation(self):
        def get(project):return json.loads(self.req("/api/workflow",project=project)[1])
        old=get(self.project);other=get(self.real_project)
        draft=old["draft"]["config"]
        draft["context"]="Public fictional project context"
        draft["agents"].append({"id":"fixture_advisor","name":"Fixture Advisor","role":"advisory","parent":"ceo","responsibility":"Review proposals only"})
        origin=self.server.origin
        self.assertEqual(self.req("/api/workflow/draft",{"config":draft,"expected_revision":old["draft"]["revision"]},project=self.project)[0],403)
        code,raw,_=self.req("/api/workflow/draft",{"config":draft,"expected_revision":old["draft"]["revision"]},project=self.project,origin=origin)
        self.assertEqual(code,200);saved=json.loads(raw);self.assertIsNone(saved["active"])
        self.assertEqual(self.req("/api/workflow/publish",{"expected_revision":old["draft"]["revision"]},project=self.project,origin=origin)[0],409)
        code,raw,_=self.req("/api/workflow/publish",{"expected_revision":saved["draft"]["revision"]},project=self.project,origin=origin)
        self.assertEqual(code,200);active=json.loads(raw)["active"];self.assertEqual(active["version"],1)
        self.assertEqual(get(self.real_project),other)
        self.assertEqual(active["config"]["agents"][-1]["id"],"fixture_advisor")
        # No runtime calls from design publication.
        self.assertEqual(len(self.provider.calls),1)
    def test_project_chat_scoped_actual_backend_fixture(self):
        origin=self.server.origin
        req={"thread_id":"fixture_thread","role_id":"designer","scope":"synthetic",
             "request_id":"fixture_request","text":"One fictional design idea","attestation":True}
        self.assertFalse(json.loads(self.req("/api/chat/status",project=self.real_project)[1])["available"])
        self.assertEqual(self.req("/api/chat/send",req,project=self.project)[0],403)
        self.assertEqual(self.req("/api/chat/send",{**req,"attestation":False},project=self.project,origin=origin)[0],409)
        self.assertEqual(self.req("/api/chat/send",req,project=self.real_project,origin=origin)[0],409)
        code,raw,_=self.req("/api/chat/send",req,project=self.project,origin=origin)
        self.assertEqual(code,200);result=json.loads(raw);self.assertEqual(result["reply"],"Fixture proposal text")
        self.assertTrue(result["proposal_only"]);self.assertFalse(result["tools"])
        code,raw,_=self.req("/api/chat/history",project=self.project,extra={"X-Council-Thread":"fixture_thread"})
        self.assertEqual(code,200);self.assertEqual(len(json.loads(raw)["turns"]),1)
        self.assertEqual(self.req("/api/chat/send",req,project=self.project,origin=origin)[0],409)
        state=json.loads(self.req("/api/state",project=self.project)[1]);self.assertTrue(any(e["action"]=="chat_turn_completed" for e in state["activity"]))
        self.assertEqual(len(self.provider.calls),2)
    def test_same_scope_owner_policy_version_rebind(self):
        q=w.launcher.q;db=q.open_db(":memory:",self.project)
        try:
            cfg={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/private/runtime","archive_path":"/private/archive","model_path":"/private/model"}
            approval={"provider":"local_qwen3","model":cfg["model"],"scope":"bounded_read_only_native","reviewer":"fixture_qa","artifact_id":"artifact:approval-fixture"}
            provider=FakeProvider();c=w.launcher.LocalCouncil(db,"fixture_policy",cfg,approval,_provider=provider)
            policy={"provider":"local_qwen3","model":cfg["model"],"project":self.project,"scope":"bounded_public_synthetic_chat","reviewer":"fixture_qa","artifact_id":"artifact:chat-fixture",
                    "allowed_fixed_roles":["developer","designer"],"allow_advisory":True,"allow_children":False}
            chat=w.ApprovedChatPolicy(c,policy)
            self.assertEqual(set(chat.status(self.project)["roles"]),{"developer","designer"})
            m=w._load_module("workflow");state=m.get_workflow(db);draft=state["draft"]["config"]
            draft["agents"].append({"id":"new_advisor","name":"New Advisor","role":"advisory","parent":"ceo","responsibility":"Read-only proposals"})
            saved=m.save_draft(db,draft,state["draft"]["revision"]);m.publish(db,saved["draft"]["revision"])
            st=chat.status(self.project);self.assertEqual(st["workflow_version"],1)
            self.assertEqual(st["roles"]["new_advisor"]["role"],"developer")
            self.assertNotIn("security_specialist",st["roles"]);self.assertNotIn("designer_child_1",st["roles"])
            self.assertEqual(len(provider.calls),1)
            with self.assertRaises(Exception):chat.send(self.project,"thread","security_specialist","synthetic","req","Hello")
            self.assertEqual(len(provider.calls),1)
        finally:db.close()
    def test_static_assets_csp_and_no_raw_review_inputs(self):
        code,body,headers=self.req("/",token=None)
        self.assertEqual(code,200);self.assertIn(b"Project",body);self.assertIn(b"Proposal review",body)
        self.assertIn("default-src 'none'",headers["Content-Security-Policy"])
        js=self.req("/private_web.js",token=None)[1]
        self.assertIn(b"textContent",js);self.assertNotIn(b"localStorage",js);self.assertNotIn(b"innerHTML",js);self.assertNotIn(b"lease",js)
        self.assertEqual(self.req("/../../etc/passwd",token=None)[0],404)
    def test_duplicate_json_and_invalid_framing(self):
        for raw in ('{"role":"designer","role":"security_specialist","enabled":false}','x'*17000):
            self.assertEqual(self.req("/api/toggle",raw,project=self.project,origin=self.server.origin)[0],400)
        self.assertEqual(self.req("/api/toggle",{"role":"designer","enabled":False},project=self.project,origin=self.server.origin,extra={"Transfer-Encoding":"identity"})[0],400)
if __name__=="__main__":unittest.main()
