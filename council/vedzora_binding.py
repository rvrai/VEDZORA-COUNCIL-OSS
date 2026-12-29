"""Fictional public-site demo binding. No real repository or agent execution."""
import json
import re
import secrets
import time
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec

_spec=spec_from_file_location("core_transport_for_binding",Path(__file__).with_name("core_transport.py"))
core=module_from_spec(_spec);_spec.loader.exec_module(core)
q=core.designer.q
PROJECT=q.PUBLIC_DEMO_PROJECT
REPO=q.PUBLIC_DEMO_REPO
REF=q.PUBLIC_DEMO_REF
BASE=q.PUBLIC_DEMO_BASE
BRANCH=q.PUBLIC_DEMO_BRANCH
TASK="COUNCIL-UX-101"
APPROVAL={"project":PROJECT,"repository":REPO,"source_visibility":"public","ref":REF,
          "base":BASE,"mode":"read_only_design","owner_approved":True}
READ_PATHS=q.PUBLIC_DEMO_READ_PATHS
SEC_TASK="COUNCIL-SEC-101"
SEC_PATH=q.PUBLIC_DEMO_SECURITY_PATH
SECURITY_APPROVAL={**APPROVAL,"mode":"read_only_security","source_path":SEC_PATH}
SEC_ACCEPTANCE=("Defensive static source review only; no mutation, scan or target interaction",
                "Ground all observations in approved public source evidence",
                "Unresolved findings and coverage require independent review; no clearance")
ACCEPTANCE=("Create independent design rationale; no source mutation",
            "Compact professional responsive public site, preserve established identity",
            "Preserve routes, content truth, accessibility, auth and SEO",
            "Propose exact public UI paths for independent review")
REF_ID=re.compile(r"artifact:[A-Za-z0-9_-]{1,64}")

class BindingError(Exception):pass

def initialize(db,approval=None,object_format=None,*,security_approval=None):
    """Create one explicit read-only task in a fresh separate ledger; no lease or runtime."""
    if approval!=APPROVAL or type(approval.get("owner_approved")) is not bool:
        raise BindingError("exact explicit reviewed public project approval required")
    if not q.vedzora_format_attested(object_format):
        raise BindingError("independently verified repository object format required; trial held")
    if security_approval is not None and not _security_ok(security_approval):
        raise BindingError("exact explicit security source-only approval required")
    q.begin(db)
    try:
        if q.workspace_status(db)["project"]!=PROJECT or db.execute("SELECT 1 FROM tasks LIMIT 1").fetchone():
            raise BindingError("fresh exact project ledger required")
        db.execute("CREATE TABLE IF NOT EXISTS vedzora_trial_binding (singleton INTEGER PRIMARY KEY CHECK(singleton=1), binding TEXT NOT NULL)")
        if db.execute("SELECT 1 FROM vedzora_trial_binding").fetchone():
            raise BindingError("project binding immutable")
        db.execute("INSERT INTO vedzora_trial_binding VALUES(1,?)",(json.dumps({"approval":APPROVAL,"object_format":object_format,**({"security_approval":security_approval} if security_approval is not None else {})},sort_keys=True),))
        task={"task_id":TASK,"title":"Fictional public-site design brief","owner_role":"designer","dependent_task_ids":[],
              "acceptance":list(ACCEPTANCE),"allowed_mutation_scope":"read_only",
              "permitted_path_scope":list(READ_PATHS),"approval_required":[]}
        q.validate_task(task)
        # Only this fixed task may be inserted; generic insert_task is denied.
        db.execute("INSERT INTO tasks(id,title,role,deps,acceptance,scope,path_scope,approval_required,branch,base_head,status) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (TASK,task["title"],"designer","[]",json.dumps(list(ACCEPTANCE)),"read_only",json.dumps(list(READ_PATHS)),"[]",BRANCH,BASE,"queued"))
        q.event(db,TASK,"created","queue",{"initial_status":"queued"})
        q.event(db,TASK,"read_only_project_bound","controller",{"base":BASE,"runtime":False,"branch_created":False})
        if security_approval is not None:_insert_security(db)
        db.commit()
    except BaseException:
        db.rollback();raise

def _security_ok(approval):
    return type(approval) is dict and approval==SECURITY_APPROVAL and type(approval["owner_approved"]) is bool

def _insert_security(db):
    # Exact dedicated task; never generic mutable insertion.
    db.execute("INSERT INTO tasks(id,title,role,deps,acceptance,scope,path_scope,approval_required,branch,base_head,status) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (SEC_TASK,"Fictional public-site defensive source review","security_specialist","[]",json.dumps(list(SEC_ACCEPTANCE)),
                "read_only",json.dumps([SEC_PATH]),"[]",BRANCH,BASE,"queued"))
    q.event(db,SEC_TASK,"created","queue",{"initial_status":"queued"})
    q.event(db,SEC_TASK,"read_only_security_bound","controller",{"base":BASE,"runtime":False,"branch_created":False})

def enable_security(db,approval=None):
    """Explicit one-time additive binding for an already verified Designer ledger."""
    if not _security_ok(approval):raise BindingError("exact explicit source-only security approval required")
    q.begin(db)
    try:
        if q.workspace_status(db)["project"]!=PROJECT:
            raise BindingError("exact existing public project required")
        row=db.execute("SELECT binding FROM vedzora_trial_binding WHERE singleton=1").fetchone()
        if not row:raise BindingError("existing project binding required")
        bound=json.loads(row[0]);existing=q.load(db,TASK)
        if (set(bound)!={"approval","object_format"} or bound["approval"]!=APPROVAL
            or not q.vedzora_task_bound(db,existing,existing["worker"]) or db.execute("SELECT 1 FROM tasks WHERE id=?",(SEC_TASK,)).fetchone()):
            raise BindingError("existing exact immutable Designer binding and fresh security task required")
        bound["security_approval"]=dict(approval)
        db.execute("UPDATE vedzora_trial_binding SET binding=? WHERE singleton=1",(json.dumps(bound,sort_keys=True),))
        _insert_security(db);db.commit()
    except BaseException:
        db.rollback();raise

def _check(db,worker,lease_token,refs,attempt):
    """Read a consistent snapshot; caller supplies explicit attempt, not assumed current."""
    q.begin(db)
    try:
        if q.workspace_status(db)["project"]!=PROJECT or not q.role_enabled(db,"designer"):
            raise BindingError("exact enabled project role required")
        binding=db.execute("SELECT binding FROM vedzora_trial_binding WHERE singleton=1").fetchone()
        if not binding:
            raise BindingError("exact binding required")
        bound=json.loads(binding[0])
        fmt=bound.get("object_format")
        if bound.get("approval")!=APPROVAL or not q.vedzora_format_attested(fmt) or fmt["verified_by"]==worker:
            raise BindingError("exact independent object format binding required")
        r=q.load(db,TASK)
        if not q.vedzora_task_bound(db,r,worker):
            raise BindingError("exact read-only project binding required")
        identity=db.execute("SELECT role FROM specialist_identity WHERE worker=?",(worker,)).fetchone()
        if (not identity or identity[0]!="designer" or r["role"]!="designer" or r["scope"]!="read_only"
            or r["base_head"]!=BASE or r["branch"]!=BRANCH or json.loads(r["path_scope"])!=list(READ_PATHS)
            or json.loads(r["approval_required"]) or r["status"]!="claimed" or r["worker"]!=worker
            or type(attempt) is not int or r["attempts"]!=attempt or r["lease_until"]<=time.time()
            or not isinstance(lease_token,str) or not secrets.compare_digest(r["lease_token"] or "",lease_token)):
            raise BindingError("exact current read-only Designer lease required")
        if (type(refs) is not list or not 1<=len(refs)<=8
            or not all(isinstance(x,str) and REF_ID.fullmatch(x) for x in refs)
            or len(set(refs))!=len(refs)
            or not all(db.execute("SELECT 1 FROM handoff_artifacts WHERE task=? AND artifact_id=?",(TASK,x)).fetchone() for x in refs)):
            raise BindingError("registered opaque references only")
        db.commit()
    except BaseException:
        db.rollback();raise

def prepare(db,worker,lease_token,attempt,refs,*,cfg=None,enable_context=False):
    """Return local fixed scope envelope. Optional context GET only; never sends artifacts."""
    # Defensive immutable snapshot against caller mutating refs during the read.
    if type(refs) is not list or type(enable_context) is not bool:
        raise BindingError("explicit references and context mode required")
    refs=list(refs)
    _check(db,worker,lease_token,refs,attempt)
    if enable_context:
        receipt=core.context(cfg)
    elif cfg is None:
        receipt={"context_verified":False,"agent_executed":False,"model_called":False}
    else:
        raise BindingError("explicit context mode required")
    _check(db,worker,lease_token,refs,attempt)
    return {"type":"vedzora_designer_preflight_v1","project":PROJECT,"repository":REPO,"source_ref":REF,
            "base":BASE,"task":TASK,"mode":"read_only_design","source_paths":list(READ_PATHS),
            "artifact_ids":refs,"acceptance":list(ACCEPTANCE),"context":receipt,
            "branch_created":False,"dispatch":False,"decision":"not_reviewed"}
