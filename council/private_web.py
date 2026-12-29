"""Private, foreground, localhost Council dashboard over explicit local ledgers."""
import argparse
import json
import os
import secrets
import stat
import re
import tempfile
import unicodedata
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
from importlib.util import spec_from_file_location,module_from_spec

spec=spec_from_file_location("private_web_launcher",Path(__file__).with_name("local_launcher.py"))
launcher=module_from_spec(spec);spec.loader.exec_module(launcher)
ROOT=Path(__file__).resolve().parent
def _load_module(name):
    spec=spec_from_file_location("private_web_"+name,ROOT/(name+".py"))
    module=module_from_spec(spec);spec.loader.exec_module(module);return module

ASSETS={"/":("private_web.html","text/html; charset=utf-8"),
        "/private_web.js":("private_web.js","text/javascript; charset=utf-8"),
        "/private_web.css":("private_web.css","text/css; charset=utf-8")}
PROJECTS=(launcher.native.binding.PROJECT,launcher.native.SYNTHETIC_PROJECT)
MAX_BODY=launcher.MAX_REQUEST

class WebError(Exception):pass

def validate_project_config(cfg):
    if (type(cfg) is not dict or set(cfg)!={"projects","default_project"}
        or type(cfg["projects"]) is not list or not 1<=len(cfg["projects"])<=2):
        raise WebError("explicit bounded project allowlist required")
    projects=cfg["projects"]
    if not all(type(x) is dict and {"project","db","config","approval","startup_id"}<=set(x)<={"project","db","config","approval","startup_id","review_request","chat_approval"}
               and x["project"] in PROJECTS and all(type(x[k]) is str for k in x) for x in projects):
        raise WebError("unsupported project definition")
    if len({x["project"] for x in projects})!=len(projects) or len({x["db"] for x in projects})!=len(projects) or cfg["default_project"] not in {x["project"] for x in projects}:
        raise WebError("unique explicit project and ledger required")
    return projects,cfg["default_project"]

class ApprovedChatPolicy:
    """Rebind a private, operator-approved *text-only* role ceiling to the active design."""
    def __init__(self,controller,policy):
        self.controller=controller;self.policy=dict(policy);self.module=_load_module("project_chat")
        keys={"provider","model","project","scope","reviewer","artifact_id","allowed_fixed_roles","allow_advisory","allow_children"}
        if (type(policy) is not dict or set(policy)!=keys or policy["provider"]!="local_qwen3"
            or policy["model"]!=controller.config["model"] or policy["scope"]!="bounded_public_synthetic_chat"
            or policy["project"]!=launcher.q.workspace_status(controller.db)["project"]
            or type(policy["allowed_fixed_roles"]) is not list or not policy["allowed_fixed_roles"]
            or not all(type(r) is str and r in self.module.FIXED for r in policy["allowed_fixed_roles"])
            or len(set(policy["allowed_fixed_roles"]))!=len(policy["allowed_fixed_roles"])
            or type(policy["allow_advisory"]) is not bool or type(policy["allow_children"]) is not bool):
            raise WebError("exact owner-local chat role ceiling required")
        self.allowed=frozenset(policy["allowed_fixed_roles"])
        self.chat=None
        self._refresh()
    def _refresh(self):
        project,active=_load_module("workflow")._active_only(self.controller.db)
        version=None if active is None else active["version"]
        if self.chat is not None and self.chat.version==version:return self.chat
        roles={}
        if active is None:
            roles={r:r for r in sorted(self.allowed)}
        else:
            for a in active["config"]["agents"]:
                rid,role=a["id"],a["role"]
                if rid in self.allowed and role==rid:roles[rid]=rid
                elif self.policy["allow_children"] and rid in self.module.CHILDREN:
                    logical,fixed=self.module.CHILDREN[rid]
                    if role==logical and fixed in self.allowed:roles[rid]=fixed
                elif self.policy["allow_advisory"] and role=="advisory" and "developer" in self.allowed:roles[rid]="developer"
        approval={k:self.policy[k] for k in ("provider","model","project","scope","reviewer","artifact_id")}
        approval.update(roles=roles,workflow_version=version)
        self.chat=self.module.ProjectChat(self.controller,approval)
        return self.chat
    def status(self,project):return self._refresh().status(project)
    def history(self,project,thread):return self._refresh().history(project,thread)
    def send(self,project,thread,role,scope,request,text):
        return self._refresh().send(project,thread,role,scope,request,text)

def open_controllers(cfg):
    """Only called by the trusted local foreground CLI, never by an HTTP route."""
    projects,default=validate_project_config(cfg)
    controllers={};prepared={};chats={}
    # Validate every configured path and JSON before starting a controller.
    inputs=[]
    for item in projects:
        db_path=launcher.private_path(item["db"])
        config=launcher._read_config(item["config"]);approval=launcher._read_config(item["approval"])
        request=launcher._read_config(item["review_request"]) if "review_request" in item else None
        if request is not None:
            if (set(request)!={"action","role","task_id","worker","lease","attempt","context","registry"}
                or request["action"]!="review_assigned" or request["role"] not in launcher.native.ROLES):
                raise WebError("invalid controller-prepared review")
            prepared[item["project"]]=request
        chat_approval=launcher._read_config(item["chat_approval"]) if "chat_approval" in item else None
        inputs.append((item,db_path,config,approval,chat_approval))
    try:
        for item,path,config,approval,chat_approval in inputs:
            db=launcher._open_existing_db(str(path),item["project"])
            try:
                controller=launcher.LocalCouncil(db,item["startup_id"],config,approval)
                controllers[item["project"]]=controller
                if chat_approval is not None:
                    chats[item["project"]]=(ApprovedChatPolicy(controller,chat_approval) if "allowed_fixed_roles" in chat_approval
                                               else _load_module("project_chat").ProjectChat(controller,chat_approval))
            except BaseException:
                if item["project"] not in controllers:db.close()
                raise
        return controllers,default,prepared,chats
    except BaseException:
        for c in controllers.values():c.db.close()
        raise

def activity(controller,tasks):
    """Project-local real ledger events only; bounded safe projection."""
    roles=set(launcher.q.ROLES)|{"owner","controller","queue"}
    allowed={"created","claimed","submitted","handoff","role_toggle","lease_expired","blocked_environment",
             "environment_recovery_claimed","senior_advisory_review","reviewed","submitted_scope_reviewed",
             "imported_scoped_review","read_only_project_bound","read_only_security_bound","stack_startup_preflight",
             "workflow_published","native_review_completed","chat_turn_completed","native_provider_start","native_provider_return","native_provider_fail","native_review_held","native_proposal_validated"}
    statuses={"queued","claimed","submitted","verified","scoped_verified","blocked_approval","blocked_environment","failed"}
    task_roles={r["id"]:r["role"] for r in tasks};out=[]
    # Bound the SQL read instead of serializing arbitrary full event history.
    rows=controller.db.execute("SELECT task,action,at,details FROM events ORDER BY id DESC LIMIT 120").fetchall()
    for r in reversed(rows):
        if r["action"] not in allowed or (r["task"]!="workspace" and r["task"] not in task_roles):continue
        d=json.loads(r["details"]);role=d.get("role",task_roles.get(r["task"]))
        event={"task":r["task"],"action":r["action"],"at":r["at"]}
        if role in roles:event["role"]=role
        for k in ("from_role","to_role"):
            if d.get(k) in roles:event[k]=d[k]
        if d.get("next") in statuses:event["state"]=d["next"]
        if r["action"]=="role_toggle" and type(d.get("to")) is bool:event["enabled"]=d["to"]
        if r["action"].startswith("native_") and d.get("stage") in ("lead_plan","child_review","lead_synthesis"):
            event["stage"]=d["stage"]
        for k in ("version","revision","model_calls","turn_index","ordinal"):
            if type(d.get(k)) is int and 0<=d[k]<2**62:event[k]=d[k]
        out.append(event)
    return out

def safe_state(controller):
    s=controller.status();w=launcher.q.workspace_status(controller.db)
    # Deliberately do not serialize raw task evidence, worker/lease, database
    # paths, source, review notes, approval wording or startup identifier.
    tasks=[{"id":r["id"],"role":r["role"],"status":r["status"],"attempts":r["attempts"],
            "approval_held":bool(r["approval_required"])} for r in launcher.q.status(controller.db)]
    lifecycle={r:{k:v for k,v in data.items() if k in ("engine","desired_enabled","state","runtime_ready","dispatch","start_requested","stop_requested")}
               for r,data in s["lifecycle"]["roles"].items()}
    return {"project":w["project"],"roles":w["roles"],"specialists":lifecycle,"tasks":tasks,
            "local_provider":s["local_provider"],"original_aioncore_runtime":False,"original_decepticon_runtime":False,
            "automatic_dispatch":False,"local_foreground_only":True,"activity":activity(controller,tasks)}

def safe_proposal(result):
    # Existing trusted NativeStack emits a closed, typed proposal. Preserve
    # actual proposal/receipt trace, not the raw request or private local paths.
    keys=("project","task","role","artifact_id","source_sha256","proposal","provider_receipts",
          "proposal_only","independent_review_required","automatic_submit","original_upstream_runtime","implementation_authorized","dispatch")
    value={k:result[k] for k in keys}
    p=value["proposal"];children=p.get("children",[]);receipts=value["provider_receipts"]
    if type(children) is list and len(receipts)==len(children)+2:
        stages=[{"stage":"lead_plan","logical_role":value["role"],"provider_receipt":receipts[0]}]
        for i,child in enumerate(children):
            child_id=child.get("id",child.get("objective_id"))
            if isinstance(child_id,str):
                stages.append({"stage":"child_review","logical_role":child_id,"provider_receipt":receipts[i+1]})
        stages.append({"stage":"lead_review","logical_role":value["role"],"provider_receipt":receipts[-1]})
        if len(stages)==len(receipts):value["logical_stage_receipts"]=stages
    return value

V2_GET={"/api/v2/projects","/api/v2/providers","/api/v2/companies","/api/v2/company-chat","/api/v2/project-git"}
V2_POST={"/api/v2/projects/save","/api/v2/providers/save","/api/v2/providers/models","/api/v2/providers/default",
         "/api/v2/companies/save","/api/v2/companies/assign","/api/v2/company-chat/send",
         "/api/v2/project-git/detect","/api/v2/project-git/init","/api/v2/project-git/save"}

class V2Registry:
    """Independent advisory project IDs; never a path or legacy controller registration."""
    def __init__(self,state_dir,legacy,default_project):
        self.root=Path(state_dir)
        if not self.root.is_absolute() or self.root.resolve(strict=True)!=self.root:
            raise WebError("canonical private v2 state directory required")
        self._private(self.root,directory=True)
        self.path=self.root/"project-registry.json"
        self.legacy=tuple(legacy);self.default_project=default_project
        self.projects=self._read()
        if not self.legacy and default_project not in self.projects:
            self.save({"id":default_project,"name":"Workspace"})
    @staticmethod
    def _private(path,directory=False):
        st=path.lstat()
        if (not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))
                or st.st_uid!=os.getuid() or st.st_mode&0o077 or (not directory and st.st_nlink!=1)):
            raise WebError("owner-only v2 registry required")
    @staticmethod
    def _record(record):
        if (type(record) is not dict or set(record)!={"id","name"}
                or type(record["id"]) is not str or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",record["id"])
                or record["id"] in PROJECTS or type(record["name"]) is not str or not record["name"].strip()
                or len(record["name"].encode("utf-8"))>120
                or any(unicodedata.category(c).startswith("C") for c in record["name"])):
            raise WebError("explicit bounded advisory project definition required")
        return {"id":record["id"],"name":record["name"].strip()}
    def _read(self):
        self._private(self.root,directory=True)
        try:self._private(self.path)
        except FileNotFoundError:return {}
        if self.path.stat().st_size>32768:raise WebError("project registry limit")
        with self.path.open(encoding="utf-8") as f:state=launcher._json(f.read())
        if set(state)!={"projects"} or type(state["projects"]) is not list or len(state["projects"])>62:
            raise WebError("invalid project registry")
        records=[self._record(x) for x in state["projects"]]
        if len({x["id"] for x in records})!=len(records):raise WebError("duplicate project")
        return {x["id"]:x for x in records}
    def allowed(self,project):
        return project in self.legacy or project in self.projects
    def list(self):
        return {"projects":[{"id":p,"name":p,"legacy":True} for p in self.legacy]+
                           [{**p,"legacy":False} for p in self.projects.values()],
                "default_project":self.default_project}
    def save(self,record):
        value=self._record(record)
        if value["id"] not in self.projects and len(self.projects)>=62:raise WebError("project registry full")
        candidate={**self.projects,value["id"]:value}
        self._private(self.root,directory=True)
        if self.path.exists() or self.path.is_symlink():self._private(self.path)
        fd,name=tempfile.mkstemp(dir=self.root,prefix=".project-registry-")
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as f:
                json.dump({"projects":list(candidate.values())},f,ensure_ascii=False,separators=(",",":"))
                f.flush();os.fsync(f.fileno())
            os.replace(name,self.path)
        finally:
            if os.path.exists(name):os.unlink(name)
        self.projects=candidate
        return {**value,"legacy":False}

class V2GitSettings:
    """Project-local selected path/branch metadata; no source or credentials."""
    def __init__(self,registry,root):
        self.registry=registry
        self.workspace=None if root is None else _load_module("git_workspace").GitWorkspace(root)
        self.path=registry.root/"project-git.json"
    def _state(self):
        self.registry._private(self.registry.root,directory=True)
        try:self.registry._private(self.path)
        except FileNotFoundError:return {}
        if self.path.stat().st_size>65536:raise WebError("Git settings limit")
        with self.path.open(encoding="utf-8") as f:data=launcher._json(f.read())
        if len(data)>64:raise WebError("Git settings limit")
        for project,record in data.items():
            if (not self.registry.allowed(project) or type(record) is not dict or set(record)!={"path","planned_branch"}
                    or type(record["path"]) is not str or (record["planned_branch"] is not None and type(record["planned_branch"]) is not str)):
                raise WebError("invalid saved Git settings")
        return data
    def status(self,project):
        if self.workspace is None:return {"available":False,"settings":None,"status":None}
        settings=self._state().get(project)
        if settings is None:return {"available":True,"settings":None,"status":None}
        return {"available":True,"settings":settings,"status":self.workspace.detect(settings["path"])}
    def operate(self,project,action,request):
        if self.workspace is None:raise WebError("operator-configured Git workspace required")
        if action in ("detect","init"):
            if set(request)!={"path"}:raise WebError("explicit relative path required")
            return getattr(self.workspace,action)(request["path"])
        if action!="save" or set(request)!={"path","branch"}:raise WebError("invalid Git selection")
        result=self.workspace.validate_branch(request["path"],request["branch"])
        record={"path":result["path"],"planned_branch":result["planned_branch"]}
        state=self._state();state[project]=record
        if self.path.exists() or self.path.is_symlink():self.registry._private(self.path)
        fd,name=tempfile.mkstemp(dir=self.registry.root,prefix=".project-git-")
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as f:
                json.dump(state,f,ensure_ascii=False,separators=(",",":"))
                f.flush();os.fsync(f.fileno())
            os.replace(name,self.path)
        finally:
            if os.path.exists(name):os.unlink(name)
        return {"available":True,"settings":record,"status":result}

class V2Services:
    def __init__(self,state_dir,controllers,default,git_root=None,builtin_controller=None):
        self.registry=V2Registry(state_dir,controllers,default)
        self.git=V2GitSettings(self.registry,git_root)
        self.controllers=controllers;self.default=default;self.call_context=None
        self.builtin_controller=builtin_controller if builtin_controller is not None else controllers.get(default)
        providers=_load_module("provider_settings")
        self.builtin_model=providers.BUILTIN_MODEL
        # Only advertise the exact model configured and integrity-probed at the
        # trusted CLI startup. A web request never changes that configuration.
        current=self.builtin_controller
        callback=self._builtin_complete if self._ready(current) else None
        self.providers=providers.ProviderStore(state_dir,builtin_complete=callback)
        self.companies=_load_module("company_profiles").CompanyStore(state_dir,self.providers)
    def _ready(self,controller):
        return (controller is not None and controller.config.get("model")==self.builtin_model and controller.ready is True
                and controller.artifacts_verified is True and controller.probe_state=="local_probe_passed")
    def _builtin_complete(self,model,messages):
        if self.call_context is None or model!=self.builtin_model:raise WebError("explicit advisory context required")
        project,scope=self.call_context
        controller=self.controllers.get(project,self.builtin_controller)
        if not self._ready(controller):raise WebError("pinned builtin provider unavailable")
        controller._current()
        # The generic builtin agent adapter is never an elevated legacy role.
        # A disabled developer role prevents use of this local execution lane.
        role="developer"
        if not launcher.q.role_enabled(controller.db,role):raise WebError("local advisory lane disabled")
        # The small pinned model is not reliable at free-text end sentinels.
        # Keep the existing strict native parser and use a bounded JSON schema
        # rather than accepting truncated or ambiguous output.
        prompt=("Return a JSON object with one key parts: an array of 1 to 4 short advisory sentences, "
                "each 1 to 128 characters. No commands or execution.\n"+
                "\n".join(m["role"]+": "+m["content"] for m in messages))
        schema={"type":"object","properties":{"parts":{"type":"array","items":{"type":"string","minLength":1,"maxLength":128},
                                                               "minItems":1,"maxItems":4}},
                "required":["parts"],"additionalProperties":False}
        receipt=controller._provider.generate(dict(controller.config),role,scope,prompt,max_tokens=256,require_json=True,json_schema=schema)
        expected={"provider":"local_qwen3","model":model,"role":role,"scope":scope,"model_called":True,
                  "quality_verified":False,"tools":False,"dispatch":False,"decision":"not_reviewed"}
        if (type(receipt) is not dict or set(receipt)!=set(expected)|{"text"}
                or any(type(receipt[k]) is not type(v) or receipt[k]!=v for k,v in expected.items())
                or type(receipt["text"]) is not str):
            raise WebError("invalid builtin provider receipt")
        parsed=launcher._json(receipt["text"])
        parts=parsed.get("parts")
        if (set(parsed)!={"parts"} or type(parts) is not list or not 1<=len(parts)<=4 or
                any(type(part) is not str or not part.strip() or not 1<=len(part)<=128
                    or any(unicodedata.category(c).startswith("C") for c in part)
                    or any(x in part for x in ("COUNCIL_END_TEXT","<|","|>")) for part in parts)):
            raise WebError("invalid bounded advisory envelope")
        controller._current()
        return "\n".join(part.strip() for part in parts)
    def chat(self,project,scope,request):
        if scope not in ("public","synthetic"):raise WebError("explicit public or synthetic advisory scope required")
        self.call_context=(project,scope)
        try:return self.companies.chat(project,request["thread"],request["agent_id"],request["text"])
        finally:self.call_context=None

class PrivateWeb(HTTPServer):
    def __init__(self,port,controllers,default_project,token,prepared=None,chats=None,*,v2_state_dir=None,v2_git_root=None,v2_builtin_controller=None):
        if (type(controllers) is not dict or not set(controllers)<=set(PROJECTS)
            or (bool(controllers) and default_project not in controllers)
            or (not controllers and (v2_state_dir is None or default_project!="workspace"))
            or type(token) is not str or len(token)<32):
            raise WebError("explicit private controller allowlist required")
        self.controllers=controllers;self.default_project=default_project;self.token=token;self.last_proposals={}
        self.prepared={} if prepared is None else prepared
        self.chats={} if chats is None else chats
        if type(self.prepared) is not dict or not set(self.prepared)<=set(controllers) or type(self.chats) is not dict or not set(self.chats)<=set(controllers):
            raise WebError("prepared review must belong to configured project")
        # Initialize default project-local workflow drafts at explicit service
        # startup, not via an unauthenticated browser action.
        for controller in controllers.values():
            _load_module("workflow").get_workflow(controller.db)
        if v2_git_root is not None and v2_state_dir is None:raise WebError("v2 state required for Git workspace")
        self.v2=None if v2_state_dir is None else V2Services(v2_state_dir,controllers,default_project,v2_git_root,v2_builtin_controller)
        super().__init__(("127.0.0.1",port),Handler)
        self.host=f"127.0.0.1:{self.server_port}";self.origin="http://"+self.host

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(5)
    def log_message(self,*args):pass
    def reply(self,status,body=b"",content="application/json; charset=utf-8"):
        self.send_response(status);self.send_header("Content-Type",content);self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer");self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header("Connection","close");self.end_headers();self.wfile.write(body);self.close_connection=True
    def json(self,status,value):self.reply(status,json.dumps(value,separators=(",",":"),ensure_ascii=True).encode())
    def boundary(self,post=False):
        return (self.headers.get_all("Host",[])==[self.server.host] and
                (self.headers.get_all("Origin",[])==[self.server.origin] if post else self.headers.get_all("Origin",[]) in ([],[self.server.origin])))
    def authenticated(self):
        values=self.headers.get_all("X-Council-Token",[])
        return len(values)==1 and secrets.compare_digest(values[0].encode(),self.server.token.encode())
    def project(self):
        values=self.headers.get_all("X-Council-Project",[])
        return values[0] if len(values)==1 and values[0] in self.server.controllers else None
    def do_GET(self):
        if not self.boundary():return self.json(403,{"error":"Forbidden"})
        if self.path in ASSETS:
            name,ctype=ASSETS[self.path];return self.reply(200,(ROOT/name).read_bytes(),ctype)
        if self.path in V2_GET:
            if not self.authenticated():return self.json(403,{"error":"Forbidden"})
            return self.v2_get()
        if self.path not in ("/api/projects","/api/state","/api/workflow","/api/chat/status","/api/chat/history"):return self.json(404,{"error":"Not found"})
        if not self.authenticated():return self.json(403,{"error":"Forbidden"})
        if self.path=="/api/projects":
            return self.json(200,{"projects":list(self.server.controllers),"default_project":self.server.default_project})
        project=self.project()
        if not project:return self.json(403,{"error":"Project not allowed"})
        try:
            if self.path=="/api/workflow":
                return self.json(200,_load_module("workflow").get_workflow(self.server.controllers[project].db))
            if self.path=="/api/chat/status":
                chat=self.server.chats.get(project)
                if chat is None:return self.json(200,{"available":False,"reason":"No approved public/synthetic chat configured"})
                try:return self.json(200,{"available":True,"status":chat.status(project)})
                except Exception:return self.json(200,{"available":False,"reason":"Chat held; reopen with refreshed exact active-workflow operator approval"})
            if self.path=="/api/chat/history":
                chat=self.server.chats.get(project);threads=self.headers.get_all("X-Council-Thread",[])
                if chat is None or len(threads)!=1:raise WebError("approved chat and thread required")
                return self.json(200,chat.history(project,threads[0]))
            state=safe_state(self.server.controllers[project]);state["last_proposal"]=self.server.last_proposals.get(project);state["prepared_review_available"]=project in self.server.prepared
            return self.json(200,state)
        except Exception:return self.json(409,{"error":"Controller held"})
    def do_POST(self):
        if not self.boundary(post=True) or not self.authenticated():return self.json(403,{"error":"Forbidden"})
        v2=self.path in V2_POST
        if not v2 and self.path not in ("/api/toggle","/api/review","/api/workflow/draft","/api/workflow/publish","/api/chat/send"):return self.json(404,{"error":"Not found"})
        project=self.project() if not v2 else None
        if not v2 and not project:return self.json(403,{"error":"Project not allowed"})
        if self.headers.get_all("Transfer-Encoding",[]) or self.headers.get_all("Content-Encoding",[]):return self.json(400,{"error":"Unsupported framing"})
        if self.headers.get_all("Content-Type",[])!=["application/json"]:return self.json(415,{"error":"JSON required"})
        lengths=self.headers.get_all("Content-Length",[])
        if len(lengths)!=1 or not lengths[0].isdigit() or not 0<int(lengths[0])<=MAX_BODY:return self.json(400,{"error":"Invalid length"})
        try:
            raw=self.rfile.read(int(lengths[0]))
            if len(raw)!=int(lengths[0]):raise ValueError("truncated")
            request=launcher._json(raw.decode("utf-8"))
        except Exception:return self.json(400,{"error":"Invalid JSON"})
        if v2:return self.v2_post(request)
        c=self.server.controllers[project]
        try:
            if self.path=="/api/chat/send":
                chat=self.server.chats.get(project)
                if (chat is None or set(request)!={"thread_id","role_id","scope","request_id","text","attestation"}
                    or request["attestation"] is not True or request["scope"] not in ("public","synthetic")):
                    raise WebError("approved explicit scoped chat required")
                before=chat.history(project,request["thread_id"])
                result=chat.send(project,request["thread_id"],request["role_id"],request["scope"],request["request_id"],request["text"])
                if not any(x.get("request_id")==request["request_id"] for x in before.get("turns",[])):
                    launcher.q.event(c.db,"workspace","chat_turn_completed","controller",{"from_role":"owner","to_role":result["role"],"turn_index":result["turn_index"]})
                return self.json(200,result)
            if self.path=="/api/workflow/draft":
                if set(request)!={"config","expected_revision"}:raise WebError("invalid draft request")
                return self.json(200,_load_module("workflow").save_draft(c.db,request["config"],request["expected_revision"]))
            if self.path=="/api/workflow/publish":
                if set(request)!={"expected_revision"}:raise WebError("invalid publish request")
                module=_load_module("workflow");before=module.get_workflow(c.db)["active"]
                value=module.publish(c.db,request["expected_revision"]);after=value["active"]
                if after is not None and (before is None or before["version"]!=after["version"]):
                    launcher.q.event(c.db,"workspace","workflow_published","controller",{"version":after["version"],"revision":after["revision"]})
                return self.json(200,value)
            if self.path=="/api/toggle":
                if set(request)!={"role","enabled"} or request["role"] not in launcher.native.ROLES or type(request["enabled"]) is not bool:
                    raise WebError("invalid toggle")
                c.dispatch({"action":"toggle",**request})
                return self.json(200,safe_state(c))
            if request!={"action":"run_prepared_review"} or project not in self.server.prepared:
                raise WebError("controller-prepared review required; use private CLI otherwise")
            # Browser never receives or supplies source text, registry, worker
            # or lease. Only this explicit local owner-prepared request is used.
            prepared=self.server.prepared.pop(project)
            def observer(record):
                if record.get("project")!=project or record.get("task")!=prepared["task_id"] or record.get("role")!=prepared["role"]:return
                action={"provider_start":"native_provider_start","provider_return":"native_provider_return","provider_fail":"native_provider_fail",
                        "review_held":"native_review_held","proposal_validated":"native_proposal_validated"}.get(record.get("event"))
                if action and record.get("stage") in ("lead_plan","child_review","lead_synthesis") and type(record.get("ordinal")) is int and 1<=record["ordinal"]<=4:
                    launcher.q.event(c.db,record["task"],action,"controller",{"role":record["role"],"stage":record["stage"],"ordinal":record["ordinal"]})
            result=safe_proposal(c.dispatch(prepared,observer=observer))
            self.server.last_proposals[project]=result
            launcher.q.event(c.db,result["task"],"native_review_completed","controller",{"role":result["role"],"model_calls":len(result["provider_receipts"])})
            return self.json(200,result)
        except Exception:return self.json(409,{"error":"Request rejected or held"})

    def v2_project(self):
        values=self.headers.get_all("X-Council-Project",[])
        return values[0] if len(values)==1 and self.server.v2.registry.allowed(values[0]) else None
    def v2_get(self):
        service=self.server.v2
        if service is None:return self.json(404,{"error":"Not found"})
        try:
            if self.path=="/api/v2/projects":return self.json(200,service.registry.list())
            if self.path=="/api/v2/providers":return self.json(200,service.providers.list_profiles())
            project=self.v2_project()
            if project is None:return self.json(403,{"error":"Project not allowed"})
            if self.path=="/api/v2/project-git":return self.json(200,service.git.status(project))
            if self.path=="/api/v2/companies":
                return self.json(200,{**service.companies.list_companies(),"assigned":service.companies.project_company(project)})
            threads=self.headers.get_all("X-Council-Thread",[])
            if len(threads)!=1:raise WebError("explicit thread required")
            return self.json(200,{"assignment":service.companies.project_company(project),
                                  "history":service.companies.history(project,threads[0])})
        except Exception:return self.json(409,{"error":"Request rejected or held"})
    def v2_post(self,request):
        service=self.server.v2
        if service is None:return self.json(404,{"error":"Not found"})
        try:
            if self.path=="/api/v2/projects/save":
                values=self.headers.get_all("X-Council-Project",[])
                if len(values)!=1 or values[0]!=request.get("id"):return self.json(403,{"error":"Explicit matching project required"})
                return self.json(200,service.registry.save(request))
            if self.path=="/api/v2/providers/save":return self.json(200,service.providers.save_provider(request))
            if self.path=="/api/v2/providers/models":
                if set(request)!={"provider_id"}:raise WebError("invalid model discovery")
                return self.json(200,{"models":service.providers.discover(request["provider_id"])})
            if self.path=="/api/v2/providers/default":
                if set(request)!={"provider_id","model"}:raise WebError("invalid default selection")
                return self.json(200,service.providers.set_default(request["provider_id"],request["model"]))
            if self.path=="/api/v2/companies/save":return self.json(200,service.companies.save_company(request))
            project=self.v2_project()
            if project is None:return self.json(403,{"error":"Project not allowed"})
            if self.path.startswith("/api/v2/project-git/"):
                return self.json(200,service.git.operate(project,self.path.rsplit("/",1)[-1],request))
            if self.path=="/api/v2/companies/assign":
                if set(request)!={"company_id","version"}:raise WebError("invalid assignment")
                return self.json(200,service.companies.assign(project,request["company_id"],request["version"]))
            if set(request)!={"thread","agent_id","text"}:raise WebError("invalid advisory send")
            scopes=self.headers.get_all("X-Council-Scope",[])
            if len(scopes)!=1 or scopes[0] not in ("public","synthetic"):
                return self.json(403,{"error":"Explicit public or synthetic scope required"})
            return self.json(200,service.chat(project,scopes[0],request))
        except Exception:return self.json(409,{"error":"Request rejected or held"})

def create_token_file(value,token):
    p=Path(value)
    if not p.is_absolute() or p.parent.resolve(strict=True)!=p.parent:raise WebError("canonical private token destination required")
    st=p.parent.stat()
    if st.st_uid!=os.getuid() or st.st_mode&0o077:raise WebError("private token directory required")
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)
    fd=os.open(p,flags,0o600)
    with os.fdopen(fd,"w") as f:f.write(token)
    return p

def open_standalone_builtin(config_path,approval_path):
    """Explicitly attested pinned offline runtime; never imports project files."""
    if config_path is None and approval_path is None:return None
    if config_path is None or approval_path is None:
        raise WebError("both local provider config and approval are required")
    config=launcher._read_config(config_path);approval=launcher._read_config(approval_path)
    if config.get("model")!="qwen3-1.7b-q4km":raise WebError("exact builtin model config required")
    db=launcher.q.open_db(":memory:",launcher.native.SYNTHETIC_PROJECT)
    try:return launcher.LocalCouncil(db,"standalone_"+secrets.token_hex(16),config,approval)
    except BaseException:db.close();raise

def main():
    ap=argparse.ArgumentParser(description="Private foreground Council web dashboard")
    ap.add_argument("--projects",help="Optional legacy controller project config");ap.add_argument("--token-file",required=True);ap.add_argument("--port",type=int,default=0)
    ap.add_argument("--v2-state-dir",help="Existing canonical owner-only advisory state directory")
    ap.add_argument("--v2-git-root",help="Explicit trusted local root for relative advisory project Git paths")
    ap.add_argument("--v2-provider-config",help="Optional owner-only pinned Qwen config (standalone mode)")
    ap.add_argument("--v2-provider-approval",help="Optional explicit owner-only local runtime approval (standalone mode)")
    args=ap.parse_args();controllers={};token_path=None;builtin=None
    try:
        if args.projects is not None:
            if args.v2_provider_config is not None or args.v2_provider_approval is not None:
                raise WebError("legacy mode uses its explicit controller provider")
            cfg=launcher._read_config(args.projects)
            token=secrets.token_urlsafe(32);token_path=create_token_file(args.token_file,token)
            controllers,default,prepared,chats=open_controllers(cfg)
        else:
            if args.v2_state_dir is None:raise WebError("standalone mode requires private v2 state directory")
            # Validate the state boundary before touching runtime configuration.
            V2Registry(args.v2_state_dir,(),"workspace")
            token=secrets.token_urlsafe(32);token_path=create_token_file(args.token_file,token)
            builtin=open_standalone_builtin(args.v2_provider_config,args.v2_provider_approval)
            default="workspace";prepared={};chats={}
        with PrivateWeb(args.port,controllers,default,token,prepared,chats,v2_state_dir=args.v2_state_dir,
                        v2_git_root=args.v2_git_root,v2_builtin_controller=builtin) as server:
            print("Private Council: "+server.origin,flush=True)
            try:server.serve_forever()
            except KeyboardInterrupt:pass
        return 0
    except Exception:
        print("Private web startup rejected or held",flush=True);return 1
    finally:
        for c in controllers.values():c.db.close()
        if builtin is not None:builtin.db.close()
        if token_path is not None:
            try:token_path.unlink()
            except OSError:pass
if __name__=="__main__":raise SystemExit(main())
