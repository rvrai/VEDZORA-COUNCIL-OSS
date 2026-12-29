"""Actual loopback HTTP against synthetic local fixtures; no network model calls."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from test_private_web import w, FakeProvider, TOKEN


class V2FakeProvider(FakeProvider):
    invalid_envelope=False
    def generate(self,config,role,scope,prompt,*,max_tokens,require_json,json_schema=None):
        if json_schema is not None and "parts" in json_schema.get("properties",{}):
            assert require_json and max_tokens==256 and role=="developer"
            self.calls.append((role,scope))
            return {"provider":"local_qwen3","model":config["model"],"role":role,"scope":scope,
                    "text":json.dumps({"parts":[] if self.invalid_envelope else ["Fixture proposal text"]}),"model_called":True,
                    "quality_verified":False,"tools":False,"dispatch":False,"decision":"not_reviewed"}
        return super().generate(config,role,scope,prompt,max_tokens=max_tokens,require_json=require_json,json_schema=json_schema)

class V2HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.v2_dir=self.root/"v2";self.v2_dir.mkdir(mode=0o700)
        self.git_dir=self.root/"git";self.git_dir.mkdir(mode=0o700);(self.git_dir/"fixture").mkdir(mode=0o700)
        self.project=w.launcher.native.SYNTHETIC_PROJECT
        self.provider=V2FakeProvider();self.ready=threading.Event()
        self.errors=[]
        def run():
            db=None
            try:
                db=w.launcher.q.open_db(self.root/"fixture.sqlite",self.project)
                w.launcher.q.initialize(db,[{"task_id":"COUNCIL-UX-001","title":"Fixture","owner_role":"designer","dependent_task_ids":[],"acceptance":["Fixture"],"allowed_mutation_scope":"read_only","permitted_path_scope":["example/ui.ts"],"approval_required":[]}])
                config={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/fake/runtime",
                        "archive_path":"/fake/archive","model_path":"/fake/model"}
                approval={"provider":"local_qwen3","model":config["model"],"scope":"bounded_read_only_native",
                          "reviewer":"fixture_qa","artifact_id":"artifact:approval-fixture"}
                c=w.launcher.LocalCouncil(db,"v2_fixture_start",config,approval,_provider=self.provider)
                with w.PrivateWeb(0,{self.project:c},self.project,TOKEN,v2_state_dir=self.v2_dir,v2_git_root=self.git_dir) as self.server:
                    self.ready.set();self.server.serve_forever(poll_interval=.05)
            except BaseException as e:self.errors.append(e);self.ready.set()
            finally:
                if db:db.close()
        self.thread=threading.Thread(target=run);self.thread.start()
        self.assertTrue(self.ready.wait(5))
        if self.errors:raise self.errors[0]
    def tearDown(self):
        if hasattr(self,"server"):self.server.shutdown()
        self.thread.join(5);self.tmp.cleanup()
    def req(self,path,body=None,*,project=None,token=TOKEN,origin=True,extra=None):
        with_conn=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=5)
        headers={}
        if token is not None:headers["X-Council-Token"]=token
        if project is not None:headers["X-Council-Project"]=project
        if body is not None:
            headers["Content-Type"]="application/json"
            if origin is True:headers["Origin"]=self.server.origin
            elif origin:headers["Origin"]=origin
            body=json.dumps(body)
        headers.update(extra or {})
        try:
            with_conn.request("GET" if body is None else "POST",path,body=body,headers=headers)
            response=with_conn.getresponse();raw=response.read()
            return response.status,json.loads(raw)
        finally:with_conn.close()
    @staticmethod
    def company():
        def agent(agent_id,parent):
            return {"id":agent_id,"name":agent_id,"role":"Advisor","responsibility":"Give a short safe advisory response",
                    "skills":[],"monitors":[],"parent":parent,"model":None}
        return {"id":"fixture-co","name":"Fixture Company","entry_agent":"lead",
                "agents":[agent("lead",None),agent("child","lead")],"handoffs":[{"from":"lead","to":"child"}]}
    def register(self,p):
        return self.req("/api/v2/projects/save",{"id":p,"name":"Synthetic "+p},project=p)
    def configure(self):
        self.assertEqual(self.req("/api/v2/providers/default",{"provider_id":"local-qwen","model":"qwen3-1.7b-q4km"})[0],200)
        self.assertEqual(self.req("/api/v2/companies/save",self.company())[1]["version"],1)
        self.assertEqual(self.register("alpha")[0],200)
        self.assertEqual(self.req("/api/v2/companies/assign",{"company_id":"fixture-co","version":1},project="alpha")[0],200)
    def test_owner_boundary_registry_and_legacy_separation(self):
        for path in w.V2_GET:
            self.assertEqual(self.req(path,token=None)[0],403)
        self.assertEqual(self.register("alpha")[0],200)
        self.assertEqual(self.req("/api/v2/projects/save",{"id":"beta","name":"Beta"},project="alpha")[0],403)
        self.assertEqual(self.req("/api/v2/projects/save",{"id":"../escape","name":"Escape"},project="../escape")[0],409)
        self.assertEqual(self.req("/api/v2/projects/save",{"id":self.project,"name":"Override"},project=self.project)[0],409)
        self.assertEqual(self.req("/api/v2/projects/save",{"id":"beta","name":"Beta","path":"/etc"},project="beta")[0],409)
        self.assertEqual(self.req("/api/v2/projects/save",{"id":"beta","name":"Beta"},project="beta",origin="http://evil.invalid")[0],403)
        self.assertEqual(self.req("/api/v2/projects/save",{"id":"beta","name":"Beta"},project="beta",origin=None)[0],403)
        self.assertEqual(self.req("/api/state",project="alpha")[0],403)
        self.assertEqual(self.req("/api/projects")[1]["projects"],[self.project])
        projects=self.req("/api/v2/projects")[1]["projects"]
        self.assertEqual([p["id"] for p in projects],[self.project,"alpha"])
        # Registry can be reopened without importing a path or modifying a v1 ledger.
        reopened=w.V2Registry(self.v2_dir,[self.project],self.project)
        self.assertEqual(projects,reopened.list()["projects"])
        self.assertEqual((self.v2_dir/"project-registry.json").stat().st_mode&0o777,0o600)
    def test_provider_write_only_keys_and_no_default_network(self):
        initial=self.req("/api/v2/providers")[1]
        self.assertEqual(initial["profiles"][0]["id"],"local-qwen")
        self.assertTrue(initial["profiles"][0]["enabled"])
        self.assertEqual(self.req("/api/v2/providers/models",{"provider_id":"local-qwen"})[1],{"models":["qwen3-1.7b-q4km"]})
        secret="synthetic-key-do-not-return"
        profile={"id":"external-fixture","label":"Disabled fixture","kind":"openai","enabled":False,"api_key":secret}
        code,result=self.req("/api/v2/providers/save",profile)
        self.assertEqual(code,200);self.assertTrue(result["has_key"])
        self.assertNotIn(secret,json.dumps(result))
        self.assertNotIn(secret,json.dumps(self.req("/api/v2/providers")[1]))
        self.assertEqual(self.req("/api/v2/providers/default",{"provider_id":"external-fixture","model":"test-model"})[0],409)
        self.assertEqual(len(self.provider.calls),1)
    def test_git_explicit_local_init_and_branch_plan_isolation(self):
        self.assertEqual(self.register("alpha")[0],200);self.assertEqual(self.register("beta")[0],200)
        path="/api/v2/project-git"
        self.assertEqual(self.req(path,project="alpha")[1],{"available":True,"settings":None,"status":None})
        self.assertEqual(self.req(path+"/detect",{"path":"../"},project="alpha")[0],409)
        self.assertEqual(self.req(path+"/detect",{"path":"/etc"},project="alpha")[0],409)
        self.assertEqual(self.req(path+"/init",{"path":"fixture"},project="alpha",origin=None)[0],403)
        self.assertEqual(self.req(path+"/detect",{"path":"fixture"},project="alpha")[1]["is_git"],False)
        self.assertFalse((self.git_dir/"fixture"/".git").exists())
        code,result=self.req(path+"/init",{"path":"fixture"},project="alpha")
        self.assertEqual(code,200);self.assertEqual(result["head_state"],"unborn")
        self.assertEqual(result["branch"],"main")
        self.assertEqual(self.req(path+"/save",{"path":"fixture","branch":"not-existing"},project="alpha")[0],409)
        code,result=self.req(path+"/save",{"path":"fixture","branch":"main"},project="alpha")
        self.assertEqual(code,200);self.assertEqual(result["settings"],{"path":"fixture","planned_branch":"main"})
        self.assertEqual(self.req(path,project="alpha")[1]["settings"],result["settings"])
        self.assertIsNone(self.req(path,project="beta")[1]["settings"])
        self.assertEqual((self.v2_dir/"project-git.json").stat().st_mode&0o777,0o600)
        self.assertEqual((self.git_dir/"fixture"/".git"/"HEAD").read_text(),"ref: refs/heads/main\n")
        self.assertNotIn("remote",(self.git_dir/"fixture"/".git"/"config").read_text())
        self.assertEqual(self.req(path+"/init",{"path":"fixture"},project="alpha")[0],409)

    def test_project_scoped_chat_and_immutable_assignment(self):
        self.configure();self.assertEqual(self.register("beta")[0],200)
        payload={"thread":"test","agent_id":None,"text":"Give a fictional design idea."}
        path="/api/v2/company-chat/send"
        self.assertEqual(self.req(path,payload,project="alpha")[0],403)
        self.assertEqual(self.req(path,payload,project="missing",extra={"X-Council-Scope":"synthetic"})[0],403)
        self.assertEqual(self.req(path,payload,project="beta",extra={"X-Council-Scope":"synthetic"})[0],409)
        self.assertEqual(len(self.provider.calls),1)
        status,result=self.req(path,payload,project="alpha",extra={"X-Council-Scope":"synthetic"})
        self.assertEqual(status,200)
        self.assertEqual([t["agent_id"] for t in result["turns"]],["lead","child"])
        self.assertTrue(all(t["status"]=="completed" and t["text"]=="Fixture proposal text" for t in result["turns"]))
        self.assertEqual(self.provider.calls[-2:],[("developer","synthetic"),("developer","synthetic")])
        header={"X-Council-Thread":"test"}
        history=self.req("/api/v2/company-chat",project="alpha",extra=header)[1]
        self.assertEqual(history["assignment"]["version"],1)
        self.assertEqual(history["history"]["turns"],result["turns"])
        self.assertEqual(self.req("/api/v2/company-chat",project="beta",extra=header)[1]["history"]["turns"],[])
        changed=self.company();changed["name"]="Changed"
        self.assertEqual(self.req("/api/v2/companies/save",changed)[1]["version"],2)
        self.assertEqual(self.req("/api/v2/companies",project="alpha")[1]["assigned"]["version"],1)
        self.assertEqual(self.req("/api/v2/companies/assign",{"company_id":"fixture-co","version":2},project="alpha")[0],200)
        self.assertEqual(self.req(path,payload,project="alpha",extra={"X-Council-Scope":"public"})[0],409)
        self.assertEqual(len(self.provider.calls),3)

    def test_invalid_native_envelope_holds_downstream_call(self):
        self.configure();self.provider.invalid_envelope=True
        code,result=self.req("/api/v2/company-chat/send",{"thread":"bad","agent_id":None,"text":"Fictional task"},project="alpha",
                             extra={"X-Council-Scope":"synthetic"})
        self.assertEqual(code,200)
        self.assertEqual([(turn["agent_id"],turn["status"]) for turn in result["turns"]],[("lead","failed")])
        self.assertEqual(self.provider.calls[-1],("developer","synthetic"))
        self.assertEqual(len(self.provider.calls),2)

class V2StandaloneTests(unittest.TestCase):
    def test_standalone_without_provider_does_not_fake_readiness(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with w.PrivateWeb(0,{},"workspace",TOKEN,v2_state_dir=root) as server:
                worker=threading.Thread(target=server.serve_forever,kwargs={"poll_interval":.05});worker.start()
                def req(path,body=None,project=None):
                    conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=5)
                    headers={"X-Council-Token":TOKEN}
                    if project:headers["X-Council-Project"]=project
                    if body is not None:
                        headers.update({"Origin":server.origin,"Content-Type":"application/json"});body=json.dumps(body)
                    try:
                        conn.request("GET" if body is None else "POST",path,body,headers)
                        r=conn.getresponse();return r.status,json.loads(r.read())
                    finally:conn.close()
                try:
                    self.assertEqual(req("/api/v2/projects")[1],{"projects":[{"id":"workspace","name":"Workspace","legacy":False}],"default_project":"workspace"})
                    p=req("/api/v2/providers")[1];self.assertIsNone(p["default"])
                    self.assertFalse(p["profiles"][0]["enabled"])
                    self.assertEqual(req("/api/v2/providers/models",{"provider_id":"local-qwen"})[0],409)
                    self.assertEqual(req("/api/state",project="workspace")[0],403)
                    self.assertEqual(req("/api/v2/project-git",project="workspace")[1],{"available":False,"settings":None,"status":None})
                    self.assertEqual(req("/api/v2/projects/save",{"id":"more","name":"More"},project="more")[0],200)
                finally:server.shutdown();worker.join(5)
            with w.PrivateWeb(0,{},"workspace",TOKEN,v2_state_dir=root) as restarted:
                self.assertEqual([p["id"] for p in restarted.v2.registry.list()["projects"]],["workspace","more"])
                self.assertFalse(restarted.v2.providers.list_profiles()["profiles"][0]["enabled"])

if __name__=="__main__":unittest.main()
