#!/usr/bin/env python3
"""COUNCIL task/role coordination, offline only. Never invokes providers or executes tasks."""
import argparse
import hashlib
import json
import re
import secrets
import sqlite3
import time
from pathlib import Path, PurePosixPath

ROLES = {"ceo", "hr", "cto", "developer", "tester", "designer", "security_specialist","senior_developer","junior_developer"}
SCOPES = {"read_only", "synthetic_test", "isolated_code"}
TASK_ID = re.compile(r"^COUNCIL-(?:(?:UX|SEC)-)?[0-9]{3,6}$")
WORKER_ID = re.compile(r"^[a-zA-Z0-9_-]{2,40}$")
HEAD = "0000000000000000000000000000000000000000"
BRANCH = "review/synthetic-example"
# This release ships no real project pin. The reserved legacy demonstration
# ledger uses only deliberately fictional, inert source evidence.
PUBLIC_DEMO_PROJECT = "public-site-demo"
PUBLIC_DEMO_REPO = "example/public-site-demo"
PUBLIC_DEMO_REF = "demo"
PUBLIC_DEMO_BRANCH = "review/public-site-demo-readonly"
PUBLIC_DEMO_BASE = hashlib.sha256(b"Council fictional public site demo v2; not a remote commit").hexdigest()
PUBLIC_DEMO_READ_PATHS = ("README.md", "src/page.js", "src/styles.css")
PUBLIC_DEMO_SECURITY_PATH = "src/format.js"

MAX_WORKERS = 3
MAX_ATTEMPTS = 3
LEASE_SECONDS = 1800

class QueueError(Exception):
    pass

def begin(db):
    db.execute("BEGIN IMMEDIATE")

def load(db, task_id):
    row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise QueueError("unknown task")
    return row

def event(db, task, action, worker, details=None):
    db.execute("INSERT INTO events(task,action,worker,at,details) VALUES(?,?,?,?,?)",
               (task, action, worker, time.time(), json.dumps(details or {}, sort_keys=True)))

def open_db(path, project="council"):
    db = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    # Public snapshots do not migrate or open legacy project-bound ledgers.
    # Never let a formerly reserved ledger fall through to the generic queue.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workspace'").fetchone():
        existing = db.execute("SELECT project FROM workspace WHERE singleton=1").fetchone()
        if existing and existing[0] != project:
            db.close()
            raise QueueError("queue DB belongs to another project; use a distinct private DB")
    if project != PUBLIC_DEMO_PROJECT and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vedzora_trial_binding'").fetchone():
        db.close()
        raise QueueError("legacy project-bound ledger requires its original private runtime")
    db.executescript("""
CREATE TABLE IF NOT EXISTS tasks(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, role TEXT NOT NULL,
 deps TEXT NOT NULL, acceptance TEXT NOT NULL, scope TEXT NOT NULL,
 path_scope TEXT NOT NULL, approval_required TEXT NOT NULL,
 branch TEXT NOT NULL, base_head TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
 worker TEXT, lease_token TEXT, lease_until REAL,
 evidence TEXT, reviewer TEXT, review TEXT
);
CREATE TABLE IF NOT EXISTS workspace(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), project TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS specialist_identity(
 worker TEXT PRIMARY KEY, role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS senior_reviews(
 task TEXT PRIMARY KEY, reviewer TEXT NOT NULL, candidate_head TEXT NOT NULL, record TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS handoff_artifacts(
 task TEXT NOT NULL, artifact_id TEXT NOT NULL, PRIMARY KEY(task,artifact_id)
);
CREATE TABLE IF NOT EXISTS role_toggles(
 role TEXT PRIMARY KEY CHECK(role IN ('designer','security_specialist')),
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
);
CREATE TABLE IF NOT EXISTS restricted_workers(
 worker TEXT PRIMARY KEY, role TEXT NOT NULL CHECK(role='security_specialist')
);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 task TEXT NOT NULL, action TEXT NOT NULL, worker TEXT NOT NULL,
 at REAL NOT NULL, details TEXT NOT NULL
);
""")
    if not isinstance(project,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",project):
        db.close()
        raise QueueError("invalid project identity")
    if not db.execute("SELECT 1 FROM workspace WHERE singleton=1").fetchone() and db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] and project!="council":
        db.close()
        raise QueueError("legacy populated queue must bind to council")
    db.execute("INSERT OR IGNORE INTO workspace VALUES(1,?)",(project,))
    if db.execute("SELECT project FROM workspace WHERE singleton=1").fetchone()[0]!=project:
        db.close()
        raise QueueError("queue DB belongs to another project; use a distinct private DB")
    db.executemany("INSERT OR IGNORE INTO role_toggles VALUES(?,1)",[("designer",),("security_specialist",)])
    return db

def role_enabled(db,role):
    row=db.execute("SELECT enabled FROM role_toggles WHERE role=?",(role,)).fetchone()
    return row is None or bool(row[0])

def workspace_status(db):
    return {"project":db.execute("SELECT project FROM workspace WHERE singleton=1").fetchone()[0],
            "roles":{r:role_enabled(db,r) for r in sorted(ROLES)},
            "adapters":{"designer":{"name":"AionUi","ref":"e108b6b56b1a6eb99a00904878d0582f657b2908","availability":"source_reference_only","mode":"offline_handoff","runtime":False},
             "security_specialist":{"name":"Decepticon","ref":"d839e0ab97f554c7b8ad0b16173def499bd24d5f","availability":"source_reference_only","mode":"offline_handoff","runtime":False,"designated_target":None,"target_isolation_verified":False}},
            "runtime_policy":"No adapters execute; operator/independent scope and isolated environment required separately"}

def set_role_enabled(db,role,enabled):
    if role not in {"designer","security_specialist"} or not isinstance(enabled,bool):
        raise QueueError("only optional specialist roles can be toggled")
    begin(db)
    try:
        old=role_enabled(db,role)
        db.execute("UPDATE role_toggles SET enabled=? WHERE role=?",(int(enabled),role))
        event(db,"workspace","role_toggle","controller",{"role":role,"from":old,"to":enabled})
        db.commit()
    except BaseException:
        db.rollback()
        raise

def register_handoff_artifact(db,task_id,artifact_id):
    """Controller-attested opaque registry reference; never resolves filesystem or remote URLs."""
    if not isinstance(artifact_id,str) or not re.fullmatch(r"artifact:[a-zA-Z0-9_-]{1,64}",artifact_id):
        raise QueueError("opaque artifact identifier required")
    load(db,task_id)
    db.execute("INSERT OR IGNORE INTO handoff_artifacts VALUES(?,?)",(task_id,artifact_id))

def handoff(db,task_id,worker,token,target_role,record,*,require_source_enabled=False):
    """Share bounded local references; does not grant permissions or dispatch."""
    worker_ok(worker)
    if type(require_source_enabled) is not bool:
        raise QueueError("invalid source enabled requirement")
    if target_role not in ROLES or not isinstance(record,dict) or set(record)!={"summary","artifact_ids","next_action"}:
        raise QueueError("structured handoff required")
    for k in ("summary","next_action"):
        if not isinstance(record[k],str) or not 0<len(record[k].strip())<=1000:
            raise QueueError("bounded handoff text required")
    refs=record["artifact_ids"]
    if not isinstance(refs,list) or not 0<len(refs)<=20 or not all(isinstance(x,str) and re.fullmatch(r"artifact:[a-zA-Z0-9_-]{1,64}",x) for x in refs):
        raise QueueError("bounded private references required")
    begin(db)
    try:
        r=load(db,task_id)
        if r["status"]!="claimed" or r["worker"]!=worker or not secrets.compare_digest(r["lease_token"] or "",token) or r["lease_until"]<=time.time():
            raise QueueError("active matching lease required")
        if require_source_enabled and not role_enabled(db,r["role"]):
            raise QueueError("source role disabled at handoff record time")
        if not all(db.execute("SELECT 1 FROM handoff_artifacts WHERE task=? AND artifact_id=?",(task_id,x)).fetchone() for x in refs):
            raise QueueError("controller-attested artifact reference for this task required")
        event(db,task_id,"handoff",worker,{"from_role":r["role"],"to_role":target_role,"recipient_enabled":role_enabled(db,target_role),"record":record,"dispatch":False})
        db.commit()
    except BaseException:
        db.rollback()
        raise

def validate_task(t):
    required = {"task_id","title","owner_role","dependent_task_ids","acceptance","allowed_mutation_scope","permitted_path_scope","approval_required"}
    if not isinstance(t, dict) or set(t) != required:
        raise QueueError("task requires exactly the declared fields")
    if not isinstance(t["task_id"],str) or not TASK_ID.fullmatch(t["task_id"]) or not isinstance(t["owner_role"],str) or t["owner_role"] not in ROLES:
        raise QueueError("invalid task ID or role")
    if not isinstance(t["allowed_mutation_scope"],str) or t["allowed_mutation_scope"] not in SCOPES or not isinstance(t["title"], str) or not t["title"].strip():
        raise QueueError("unsafe scope or empty title")
    for name in ("acceptance","permitted_path_scope","dependent_task_ids","approval_required"):
        if not isinstance(t[name], list) or not all(isinstance(x,str) and x.strip() for x in t[name]):
            raise QueueError("invalid list: "+name)
    if not t["acceptance"] or not t["permitted_path_scope"]:
        raise QueueError("acceptance and path scope required")
    if any(x in {".",".."} or x.startswith("/") or "\\" in x or ".." in PurePosixPath(x).parts or PurePosixPath(x).as_posix()!=x for x in t["permitted_path_scope"]):
        raise QueueError("path scope must be canonical relative POSIX paths")
    if len(set(t["dependent_task_ids"])) != len(t["dependent_task_ids"]) or t["task_id"] in t["dependent_task_ids"]:
        raise QueueError("duplicate or self dependency")
    if t["owner_role"] in {"ceo","hr","tester","designer","security_specialist"} and t["allowed_mutation_scope"] == "isolated_code":
        raise QueueError("only CTO/developer may edit isolated code")
    if t["owner_role"]=="junior_developer" and (not t["task_id"].startswith("COUNCIL-UX-") or t["approval_required"] or t["allowed_mutation_scope"]!="isolated_code"):
        raise QueueError("junior only explicit nonapproval isolated UI task")
    if t["owner_role"]=="security_specialist" and not t["task_id"].startswith("COUNCIL-SEC-"):
        raise QueueError("security specialists require explicit SEC task identifier")
    if t["task_id"].startswith("COUNCIL-SEC-") and t["owner_role"]=="security_specialist" and t["allowed_mutation_scope"] not in {"read_only","synthetic_test"}:
        raise QueueError("security specialists may only audit or synthetic-test")

def insert_task(db,t,head=HEAD):
    validate_task(t)
    if head!=HEAD:
        raise QueueError("generic insertion requires exact synthetic base HEAD")
    if _reserved_readonly(db):
        raise QueueError("generic insertion prohibited for reserved read-only demo")
    initial = "blocked_approval" if t["approval_required"] else "queued"
    db.execute("INSERT INTO tasks(id,title,role,deps,acceptance,scope,path_scope,approval_required,branch,base_head,status) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               (t["task_id"],t["title"],t["owner_role"],json.dumps(t["dependent_task_ids"]),json.dumps(t["acceptance"]),t["allowed_mutation_scope"],json.dumps(t["permitted_path_scope"]),json.dumps(t["approval_required"]),BRANCH,head,initial))
    event(db,t["task_id"],"created","queue",{"initial_status":initial})

def add_task(db,t,head=HEAD):
    """Append a new immutable task; dependencies must already exist, preventing cycles."""
    validate_task(t)
    if _reserved_readonly(db):
        raise QueueError("reserved demo uses explicit read-only Designer binding only")
    if head != HEAD:
        raise QueueError("unverified base HEAD")
    begin(db)
    try:
        if db.execute("SELECT 1 FROM tasks WHERE id=?",(t["task_id"],)).fetchone():
            raise QueueError("duplicate task ID; existing record is immutable")
        for dep in t["dependent_task_ids"]:
            load(db,dep)
        insert_task(db,t,head)
        db.commit()
    except BaseException:
        db.rollback()
        raise

def initialize(db, tasks, head=HEAD):
    if _reserved_readonly(db):
        raise QueueError("reserved demo uses explicit read-only Designer binding only")
    if head != HEAD:
        raise QueueError("unverified base HEAD; update project pin only after owner-reviewed rebaseline")
    if not isinstance(tasks,list) or not tasks:
        raise QueueError("nonempty task list required")
    for t in tasks:
        validate_task(t)
    ids = {t["task_id"] for t in tasks}
    if len(ids) != len(tasks):
        raise QueueError("duplicate task IDs")
    graph = {t["task_id"]: set(t["dependent_task_ids"]) for t in tasks}
    if any(not deps <= ids for deps in graph.values()):
        raise QueueError("unknown dependency")
    left = dict(graph)
    while left:
        done = {k for k,v in left.items() if not v}
        if not done:
            raise QueueError("dependency cycle")
        left = {k:v-done for k,v in left.items() if k not in done}
    begin(db)
    try:
        if db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]:
            raise QueueError("queue already initialized; preserve history")
        for t in tasks:
            insert_task(db,t,head)
        db.commit()
    except BaseException:
        db.rollback()
        raise

def worker_ok(worker):
    if not isinstance(worker,str) or not WORKER_ID.fullmatch(worker):
        raise QueueError("invalid worker identity")

def security_role_guard(db,worker,role):
    """Restrict the named specialist identity in this cooperative ledger, not OS authentication."""
    # Bind specialist identities permanently; existing role history cannot be relabelled.
    specialist={"designer","security_specialist","senior_developer","junior_developer"}
    prior=db.execute("SELECT role FROM specialist_identity WHERE worker=?",(worker,)).fetchone()
    if prior and prior[0]!=role:
        raise QueueError("registered specialist cannot switch roles")
    historical={r[0] for r in db.execute("SELECT DISTINCT role FROM tasks WHERE worker=?",(worker,))}
    if role not in specialist and historical & specialist:
        raise QueueError("existing specialist cannot switch roles")
    if role in specialist and prior is None:
        if historical- {role} or db.execute("SELECT 1 FROM tasks WHERE reviewer=?",(worker,)).fetchone():
            raise QueueError("specialist identity must be distinct")
        db.execute("INSERT INTO specialist_identity VALUES(?,?)",(worker,role))
    row=db.execute("SELECT role FROM restricted_workers WHERE worker=?",(worker,)).fetchone()
    if row is not None and role!="security_specialist":
        raise QueueError("registered security specialist cannot take other roles or approve")
    if role=="security_specialist" and row is None:
        if db.execute("SELECT 1 FROM tasks WHERE (worker=? AND role<>'security_specialist') OR reviewer=?",(worker,worker)).fetchone():
            raise QueueError("security specialist identity must be distinct from other workers/reviewers")
        db.execute("INSERT INTO restricted_workers(worker,role) VALUES(?,'security_specialist')",(worker,))

def expire(db):
    now = time.time()
    for r in db.execute("SELECT * FROM tasks WHERE status='claimed' AND lease_until<=?",(now,)).fetchall():
        state = "failed" if r["attempts"] >= MAX_ATTEMPTS else "queued"
        db.execute("UPDATE tasks SET status=?,worker=NULL,lease_token=NULL,lease_until=NULL WHERE id=?",(state,r["id"]))
        event(db,r["id"],"lease_expired",r["worker"],{"next":state})

def eligible(db,r):
    if r["status"]!="queued" or json.loads(r["approval_required"]):
        return False
    return all(load(db,dep)["status"]=="verified" for dep in json.loads(r["deps"]))

def mutation_conflict(db,r):
    if r["scope"]!="isolated_code":
        return False
    active = [p for row in db.execute("SELECT * FROM tasks WHERE status IN ('claimed','submitted') AND scope='isolated_code' AND id<>?",(r["id"],)) for p in json.loads(row["path_scope"])]
    entries=json.loads(r["path_scope"])
    return any(a==b or a.startswith(b+"/") or b.startswith(a+"/") for a in active for b in entries)

def claim(db, role, worker):
    worker_ok(worker)
    if role not in ROLES:
        raise QueueError("invalid role")
    begin(db)
    try:
        if not role_enabled(db,role):
            raise QueueError("role disabled for this project; existing leases unchanged")
        security_role_guard(db,worker,role)
        expire(db)
        if db.execute("SELECT COUNT(*) FROM tasks WHERE status='claimed'").fetchone()[0]>=MAX_WORKERS:
            raise QueueError("concurrency limit reached")
        if db.execute("SELECT COUNT(*) FROM tasks WHERE status='claimed' AND worker=?",(worker,)).fetchone()[0]:
            raise QueueError("worker already has a task")
        # Tasks sharing mutation paths remain held through independent review.
        for r in db.execute("SELECT * FROM tasks WHERE role=? AND status='queued' ORDER BY id",(role,)).fetchall():
            if _reserved_readonly(db) and not vedzora_task_bound(db,r,worker):
                continue
            if not eligible(db,r) or mutation_conflict(db,r):
                continue
            token=secrets.token_urlsafe(32)
            db.execute("UPDATE tasks SET status='claimed',worker=?,lease_token=?,lease_until=?,attempts=attempts+1 WHERE id=?",(worker,token,time.time()+LEASE_SECONDS,r["id"]))
            event(db,r["id"],"claimed",worker,{"role":role})
            result=serialize(load(db,r["id"]),hazard_token=True)
            db.commit()
            return result
        db.commit()
        return None
    except BaseException:
        db.rollback()
        raise

def _reserved_readonly(db):
    """Hold reserved demo or old bound ledger even if identity was tampered."""
    return (workspace_status(db)["project"] == PUBLIC_DEMO_PROJECT
            or bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vedzora_trial_binding'").fetchone()))

# Two locally authored inert fixture blobs. These hashes demonstrate canonical
# Git object framing, not remote repository evidence or a real checked-out site.
def _fixture_blob(path, raw):
    header = ("blob " + str(len(raw)) + "\0").encode()
    return {"path":path,"size":len(raw),
            "raw_sha256":hashlib.sha256(raw).hexdigest(),
            "git_blob_sha256":hashlib.sha256(header+raw).hexdigest()}

VEDZORA_BLOB_PROOFS=(
    _fixture_blob("src/styles.css", b".demo-card { padding: 1rem; }\n"),
    _fixture_blob("README.md", b"# Fictional demo fixture\n"),
)

def vedzora_format_attested(record):
    """Trusted controller attestation of synthetic repository format evidence.

    Fictional format response or independently verified exact two fixture Git
    SHA256 blob objects; never infer from length. Caller retains actual evidence.
    """
    if (type(record) is not dict or record.get("repository")!=PUBLIC_DEMO_REPO or record.get("algorithm")!="sha256"
        or not isinstance(record.get("verified_by"),str) or not WORKER_ID.fullmatch(record["verified_by"])
        or not isinstance(record.get("artifact_id"),str) or not re.fullmatch(r"artifact:[A-Za-z0-9_-]{1,64}",record["artifact_id"])):
        return False
    common={"repository","algorithm","source","verified_by","artifact_id"}
    if record.get("source")=="fixture_repository_hash_algorithm":
        return set(record)==common
    if (record.get("source")!="fixture_verified_sha256_blob_objects"
        or set(record)!=common|{"ref","base","source_visibility","proofs"}
        or record["ref"]!=PUBLIC_DEMO_REF or record["source_visibility"]!="public"
        or record["base"]!=PUBLIC_DEMO_BASE
        or type(record["proofs"]) is not list or len(record["proofs"])!=2
        or not all(type(proof) is dict and set(proof)=={"path","size","raw_sha256","git_blob_sha256"}
                   and type(proof["path"]) is str and type(proof["size"]) is int for proof in record["proofs"])):
        return False
    return sorted(record["proofs"],key=lambda x:x["path"])==sorted(VEDZORA_BLOB_PROOFS,key=lambda x:x["path"])

def vedzora_task_bound(db,r,worker):
    """Only exact immutable read-only task and independent object-format attestation."""
    if workspace_status(db)["project"] != PUBLIC_DEMO_PROJECT: return False
    base=PUBLIC_DEMO_BASE
    expected={"project":PUBLIC_DEMO_PROJECT,"repository":PUBLIC_DEMO_REPO,"source_visibility":"public",
              "ref":PUBLIC_DEMO_REF,"base":base,"mode":"read_only_design","owner_approved":True}
    schemas={
        "COUNCIL-UX-101":("designer","Fictional public-site design brief",
            list(PUBLIC_DEMO_READ_PATHS),
            ["Create independent design rationale; no source mutation",
            "Compact professional responsive public site, preserve established identity",
            "Preserve routes, content truth, accessibility, auth and SEO",
            "Propose exact public UI paths for independent review"]),
        "COUNCIL-SEC-101":("security_specialist","Fictional public-site defensive source review",
            [PUBLIC_DEMO_SECURITY_PATH],["Defensive static source review only; no mutation, scan or target interaction",
            "Ground all observations in approved public source evidence",
            "Unresolved findings and coverage require independent review; no clearance"])}
    shape=schemas.get(r["id"])
    if (not shape or r["role"]!=shape[0] or r["scope"]!="read_only" or r["base_head"]!=base
        or r["branch"]!=PUBLIC_DEMO_BRANCH or json.loads(r["deps"]) or json.loads(r["approval_required"])
        or json.loads(r["path_scope"])!=shape[2] or r["title"]!=shape[1] or json.loads(r["acceptance"])!=shape[3]):
        return False
    # A fresh unbound reserved workspace must never claim anything.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vedzora_trial_binding'").fetchone():
        return False
    row=db.execute("SELECT binding FROM vedzora_trial_binding WHERE singleton=1").fetchone()
    if not row:return False
    binding=json.loads(row[0]);fmt=binding.get("object_format")
    if (binding.get("approval")!=expected or type(binding["approval"]["owner_approved"]) is not bool
        or not vedzora_format_attested(fmt) or fmt["verified_by"]==worker):
        return False
    if r["id"]=="COUNCIL-SEC-101":
        sec={**expected,"mode":"read_only_security","source_path":PUBLIC_DEMO_SECURITY_PATH}
        return binding.get("security_approval")==sec and type(binding["security_approval"]["owner_approved"]) is bool
    return True

def candidate_id_valid(db,r,value):
    """Keep SHA1 on all existing projects; exact read-only SHA256 only for attested fictional demo task."""
    if not _reserved_readonly(db):
        return isinstance(value,str) and re.fullmatch(r"[0-9a-f]{40}",value) is not None
    return (vedzora_task_bound(db,r,r["worker"])
            and isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value) is not None and value==r["base_head"])

def submit(db,task_id,worker,token,evidence):
    worker_ok(worker)
    if not isinstance(evidence,dict) or set(evidence)!={"summary","artifact_ids","checks","base_head","candidate_head"}:
        raise QueueError("structured evidence required")
    if not isinstance(evidence["summary"],str) or not evidence["summary"].strip() or not isinstance(evidence["artifact_ids"],list) or not evidence["artifact_ids"] or not all(isinstance(x,str) and x.strip() for x in evidence["artifact_ids"]):
        raise QueueError("summary and artifact IDs required")
    checks=evidence["checks"]
    if not isinstance(checks,list) or not checks or not all(isinstance(x,dict) and set(x)=={"check","result"} and isinstance(x["check"],str) and x["check"] and x["result"] in {"pass","fail","not_run"} for x in checks):
        raise QueueError("checks must include explicit results")
    begin(db)
    try:
        r=load(db,task_id)
        if r["status"]!="claimed" or r["worker"]!=worker or not secrets.compare_digest(r["lease_token"] or "",token) or r["lease_until"]<=time.time():
            raise QueueError("claim ownership/token expired or invalid")
        if evidence["base_head"]!=r["base_head"] or not candidate_id_valid(db,r,evidence["candidate_head"]):
            raise QueueError("invalid base/candidate HEAD")
        if r["scope"]!="isolated_code" and evidence["candidate_head"]!=r["base_head"]:
            raise QueueError("read-only or QA task cannot change HEAD")
        db.execute("UPDATE tasks SET status='submitted',evidence=?,lease_token=NULL,lease_until=NULL WHERE id=?",(json.dumps(evidence),task_id))
        event(db,task_id,"submitted",worker)
        db.commit()
    except BaseException:
        db.rollback()
        raise

def block_claim(db,task_id,worker,token,record):
    """Record an actually attempted but environment-blocked task and release its lease.

    This is NOT a review or verified state. Dependencies stay gated.
    """
    worker_ok(worker)
    required={"summary","base_head","candidate_head","artifact_ids","checks","blockers","environment"}
    if not isinstance(record,dict) or set(record)!=required or not isinstance(record["summary"],str) or not record["summary"].strip():
        raise QueueError("exact blocker evidence fields required")
    for key in ("artifact_ids","blockers"):
        if not isinstance(record[key],list) or not record[key] or not all(isinstance(x,str) and x.strip() for x in record[key]):
            raise QueueError("nonempty list required: "+key)
    checks=record["checks"]
    if not isinstance(checks,list) or not checks or not all(isinstance(x,dict) and set(x)=={"check","result"} and isinstance(x["check"],str) and x["check"].strip() and x["result"] in {"pass","fail","not_run"} for x in checks):
        raise QueueError("checks require explicit outcomes")
    if all(c["result"]=="pass" for c in checks):
        raise QueueError("block record must include failed or not-run gates")
    if not isinstance(record["environment"],dict) or not record["environment"] or not all(isinstance(k,str) and isinstance(v,str) and v.strip() for k,v in record["environment"].items()):
        raise QueueError("explicit environment observations required")
    begin(db)
    try:
        r=load(db,task_id)
        if r["status"]!="claimed" or r["worker"]!=worker or not isinstance(token,str) or not secrets.compare_digest(r["lease_token"] or "",token) or r["lease_until"]<=time.time():
            raise QueueError("claim ownership/token expired or invalid")
        if record["base_head"]!=r["base_head"] or not candidate_id_valid(db,r,record["candidate_head"]):
            raise QueueError("invalid reported head")
        if r["scope"]!="isolated_code" and record["candidate_head"]!=r["base_head"]:
            raise QueueError("read-only or QA task cannot change HEAD")
        evidence=dict(record,origin="actual_claimed_worker_blocked")
        db.execute("UPDATE tasks SET status='blocked_environment',evidence=?,lease_token=NULL,lease_until=NULL WHERE id=?",(json.dumps(evidence),task_id))
        event(db,task_id,"blocked_environment",worker,{"next":"blocked_environment","base_head":record["base_head"],"blockers":record["blockers"],"checks":checks})
        db.commit()
    except BaseException:
        db.rollback()
        raise

def resume_blocked_claim(db,task_id,worker,recovery):
    """Reopen precisely an environment-blocked task with real recovery evidence.

    Previous attempt evidence remains attached and is also preserved in history.
    This does not authorize approvals, claim any tests passed, or satisfy deps.
    """
    worker_ok(worker)
    required={"base_head","source_archive_sha256","artifact_id","resolved","still_unverified"}
    if not isinstance(recovery,dict) or set(recovery)!=required:
        raise QueueError("exact recovery evidence required")
    if not isinstance(recovery["source_archive_sha256"],str) or not re.fullmatch(r"[0-9a-f]{64}",recovery["source_archive_sha256"]) or not isinstance(recovery["artifact_id"],str) or not recovery["artifact_id"].strip():
        raise QueueError("verified source archive digest and artifact required")
    for key in ("resolved","still_unverified"):
        if not isinstance(recovery[key],list) or not recovery[key] or not all(isinstance(x,str) and x.strip() for x in recovery[key]):
            raise QueueError("explicit recovery and unresolved gates required")
    begin(db)
    try:
        expire(db)
        r=load(db,task_id)
        if not role_enabled(db,r["role"]):
            raise QueueError("role disabled for this project; no recovery claim")
        if _reserved_readonly(db) and not vedzora_task_bound(db,r,worker):
            raise QueueError("exact demo-project read-only binding required")
        security_role_guard(db,worker,r["role"])
        if r["status"]!="blocked_environment" or r["worker"]!=worker or r["attempts"]>=MAX_ATTEMPTS or recovery["base_head"]!=r["base_head"]:
            raise QueueError("matching blocked task, previous worker, attempt budget and exact base required")
        if json.loads(r["approval_required"]) or not all(load(db,d)["status"]=="verified" for d in json.loads(r["deps"])):
            raise QueueError("approval or dependency gates remain held")
        if db.execute("SELECT COUNT(*) FROM tasks WHERE status='claimed'").fetchone()[0]>=MAX_WORKERS or db.execute("SELECT 1 FROM tasks WHERE status='claimed' AND worker=?",(worker,)).fetchone():
            raise QueueError("concurrency or duplicate worker limit")
        if mutation_conflict(db,r):
            raise QueueError("conflicting mutation scope active")
        old=json.loads(r["evidence"])
        if old.get("origin")!="actual_claimed_worker_blocked":
            raise QueueError("actual prior blocked attempt evidence required")
        token=secrets.token_urlsafe(32)
        db.execute("UPDATE tasks SET status='claimed',lease_token=?,lease_until=?,attempts=attempts+1 WHERE id=?",(token,time.time()+LEASE_SECONDS,task_id))
        event(db,task_id,"environment_recovery_claimed",worker,{"next":"claimed","recovery":recovery,"previous_attempt_evidence":old})
        result=serialize(load(db,task_id),hazard_token=True)
        db.commit()
        return result
    except BaseException:
        db.rollback()
        raise

def senior_review(db,task_id,reviewer,candidate_head,notes):
    worker_ok(reviewer)
    if not isinstance(notes,str) or not 0<len(notes.strip())<=1000:
        raise QueueError("bounded senior review note required")
    begin(db)
    try:
        security_role_guard(db,reviewer,"senior_developer")
        r=load(db,task_id)
        if r["role"]!="junior_developer" or r["status"]!="submitted" or r["worker"]==reviewer:
            raise QueueError("separate senior review of submitted junior task required")
        e=json.loads(r["evidence"])
        if candidate_head!=e["candidate_head"]:
            raise QueueError("review exact submitted candidate head")
        db.execute("INSERT OR REPLACE INTO senior_reviews VALUES(?,?,?,?)",(task_id,reviewer,candidate_head,notes))
        event(db,task_id,"senior_advisory_review",reviewer,{"candidate_head":candidate_head,"approval":False})
        db.commit()
    except BaseException:
        db.rollback()
        raise

def require_senior_review(db,r,reviewer):
    if r["role"]=="junior_developer":
        s=db.execute("SELECT * FROM senior_reviews WHERE task=?",(r["id"],)).fetchone()
        if not s or s["reviewer"]==reviewer or s["candidate_head"]!=json.loads(r["evidence"])["candidate_head"]:
            raise QueueError("exact senior advisory and separate independent QA required")

def review(db,task_id,reviewer,role,decision,notes):
    worker_ok(reviewer)
    if role not in {"tester","cto"} or decision not in {"pass","fail"} or not notes.strip():
        raise QueueError("independent tester/CTO and explicit decision required")
    begin(db)
    try:
        security_role_guard(db,reviewer,role)
        r=load(db,task_id)
        if (r["id"].startswith("COUNCIL-SEC-") or r["role"]=="junior_developer") and decision=="pass":
            raise QueueError("security or junior work requires scoped review; no full gate clearance")
        if r["status"]!="submitted" or r["worker"]==reviewer or r["role"]==role:
            raise QueueError("independent role and identity required")
        if decision=="pass": require_senior_review(db,r,reviewer)
        evidence=json.loads(r["evidence"])
        if _reserved_readonly(db) and not candidate_id_valid(db,r,evidence["candidate_head"]):
            raise QueueError("exact attested project candidate required")
        if decision=="pass" and any(c["result"]!="pass" for c in evidence["checks"]):
            raise QueueError("failed or not-run checks cannot pass")
        status="verified" if decision=="pass" else ("failed" if r["attempts"]>=MAX_ATTEMPTS else "queued")
        db.execute("UPDATE tasks SET status=?,reviewer=?,review=? WHERE id=?",(status,reviewer,json.dumps({"decision":decision,"notes":notes}),task_id))
        event(db,task_id,"reviewed",reviewer,{"decision":decision,"next":status})
        db.commit()
    except BaseException:
        db.rollback()
        raise

def review_submitted_scope(db,task_id,reviewer,role,record):
    """Independently review an actual narrowly scoped submission without clearing dependency gates."""
    worker_ok(reviewer)
    documentary_fields={"artifact_ids","review_notes","checks","full_gates_not_run"}
    code_fields=documentary_fields|{"candidate_head","changed_paths"}
    if role not in {"tester","cto"} or not isinstance(record,dict) or set(record) not in (documentary_fields,code_fields):
        raise QueueError("independent scoped review required")
    if not isinstance(record["review_notes"],str) or not record["review_notes"].strip():
        raise QueueError("review notes required")
    for key in ("artifact_ids","full_gates_not_run"):
        if not isinstance(record[key],list) or not record[key] or not all(isinstance(x,str) and x.strip() for x in record[key]):
            raise QueueError("nonempty list required: "+key)
    checks=record["checks"]
    if not isinstance(checks,list) or not checks or not all(isinstance(c,dict) and set(c)=={"check","result"} and isinstance(c["check"],str) and c["check"].strip() and c["result"]=="pass" for c in checks):
        raise QueueError("only explicitly passed scoped checks accepted")
    begin(db)
    try:
        security_role_guard(db,reviewer,role)
        r=load(db,task_id)
        allowed_scopes={"read_only","isolated_code"}|({"synthetic_test"} if r["role"]=="security_specialist" else set())
        if r["status"]!="submitted" or r["worker"]==reviewer or r["role"]==role or r["scope"] not in allowed_scopes or json.loads(r["approval_required"]):
            raise QueueError("independent nonapproval submitted task required")
        require_senior_review(db,r,reviewer)
        evidence=json.loads(r["evidence"])
        if _reserved_readonly(db) and not candidate_id_valid(db,r,evidence["candidate_head"]):
            raise QueueError("exact attested project candidate required")
        if not all(c["result"]=="pass" for c in evidence["checks"]):
            raise QueueError("submitted checks must pass")
        if r["scope"]!="isolated_code" and set(record)!=documentary_fields:
            raise QueueError("documentary fields required for read-only scope")
        if r["scope"]=="isolated_code":
            if set(record)!=code_fields or record["candidate_head"]!=evidence["candidate_head"] or record["candidate_head"]==r["base_head"]:
                raise QueueError("exact independently reviewed changed candidate required")
            paths=record["changed_paths"]
            allowed=set(json.loads(r["path_scope"]))
            if not isinstance(paths,list) or not paths or not all(isinstance(x,str) and x in allowed for x in paths) or len(set(paths))!=len(paths):
                raise QueueError("all changed paths must match exact allowed paths")
        result={"decision":"scoped_pass_only","reviewer_role":role,**record}
        db.execute("UPDATE tasks SET status='scoped_verified',reviewer=?,review=? WHERE id=?",(reviewer,json.dumps(result),task_id))
        event(db,task_id,"submitted_scope_reviewed",reviewer,{"next":"scoped_verified","review":result})
        db.commit()
    except BaseException:
        db.rollback()
        raise

def record_scoped_review(db, task_id, record):
    if _reserved_readonly(db):
        raise QueueError("reserved Designer task requires actual claimed submission and independent review")
    """Import reported actual work from independently supervised workers, never simulate dispatch.

    This record is deliberately distinct from verified, never satisfies dependencies,
    never changes approval requirements, and never claims a test/controller was run here.
    Local authorization depends on the trusted parent orchestrator checking the evidence.
    """
    required={"worker","reviewer","reviewer_role","base_head","candidate_head","candidate_branch","scope_summary","artifact_ids","checks","full_gates_not_run","review_notes"}
    if not isinstance(record,dict) or set(record)!=required:
        raise QueueError("exact scoped review fields required")
    worker_ok(record["worker"]); worker_ok(record["reviewer"])
    if record["worker"]==record["reviewer"] or not isinstance(record["reviewer_role"],str) or record["reviewer_role"] not in {"tester","cto"}:
        raise QueueError("independent reviewer required")
    for key in ("scope_summary","candidate_branch","review_notes"):
        if not isinstance(record[key],str) or not record[key].strip():
            raise QueueError("nonempty scoped review field: "+key)
    if not re.fullmatch(r"review/[a-zA-Z0-9_./-]+",record["candidate_branch"]) or ".." in record["candidate_branch"]:
        raise QueueError("private review branch required")
    for key in ("artifact_ids","full_gates_not_run"):
        if not isinstance(record[key],list) or not record[key] or not all(isinstance(x,str) and x.strip() for x in record[key]):
            raise QueueError("nonempty list required: "+key)
    checks=record["checks"]
    if not isinstance(checks,list) or not checks or not all(isinstance(x,dict) and set(x)=={"check","result"} and isinstance(x["check"],str) and x["check"].strip() and x["result"]=="pass" for x in checks):
        raise QueueError("only explicitly passed scoped checks can be marked scoped_verified")
    begin(db)
    try:
        expire(db)
        r=load(db,task_id)
        if r["role"]=="junior_developer":
            raise QueueError("junior work must be leased, submitted and senior-reviewed")
        if not role_enabled(db,r["role"]):
            raise QueueError("role disabled; new imported work not allowed")
        security_role_guard(db,record["worker"],r["role"])
        security_role_guard(db,record["reviewer"],record["reviewer_role"])
        if not eligible(db,r) or r["worker"] is not None or json.loads(r["approval_required"]):
            raise QueueError("eligible unclaimed nonapproval task required; no record overwrite")
        if mutation_conflict(db,r):
            raise QueueError("conflicting mutation scope active")
        if r["role"]==record["reviewer_role"]:
            raise QueueError("independent role required")
        if record["base_head"]!=r["base_head"] or not isinstance(record["candidate_head"],str) or not re.fullmatch(r"[0-9a-f]{40}",record["candidate_head"]):
            raise QueueError("invalid base or candidate HEAD")
        if r["scope"]!="isolated_code" and record["candidate_head"]!=r["base_head"]:
            raise QueueError("read-only or QA task cannot change HEAD")
        db.execute("UPDATE tasks SET status='scoped_verified',worker=?,evidence=?,reviewer=?,review=? WHERE id=?",
                   (record["worker"],json.dumps({"origin":"reported_actual_external_work","scope_summary":record["scope_summary"],"artifact_ids":record["artifact_ids"],"checks":checks,"base_head":record["base_head"],"candidate_head":record["candidate_head"],"candidate_branch":record["candidate_branch"],"full_gates_not_run":record["full_gates_not_run"]}),record["reviewer"],json.dumps({"decision":"scoped_pass_only","notes":record["review_notes"],"reviewer_role":record["reviewer_role"]}),task_id))
        event(db,task_id,"imported_scoped_review",record["reviewer"],{"origin":"reported_actual_external_work","scope":record["scope_summary"],"worker":record["worker"],"candidate_head":record["candidate_head"],"full_gates_not_run":record["full_gates_not_run"],"next":"scoped_verified"})
        db.commit()
    except BaseException:
        db.rollback()
        raise

def history(db,task_id=None):
    if task_id is not None:
        load(db,task_id)
        rows=db.execute("SELECT * FROM events WHERE task=? ORDER BY id",(task_id,))
    else:
        rows=db.execute("SELECT * FROM events ORDER BY id")
    result=[]
    for row in rows:
        d=dict(row);d["details"]=json.loads(d["details"]);result.append(d)
    return result

def serialize(row,hazard_token=False):
    d=dict(row)
    for key in ["deps","acceptance","path_scope","approval_required","evidence","review"]:
        if d[key] is not None:
            d[key]=json.loads(d[key])
    if not hazard_token:
        d.pop("lease_token",None)
    d["workspace"]="private isolated worktree, provision and authorize separately"
    d["execution"]="manual approved worker handoff; no provider call made"
    return d

def status(db):
    return [serialize(r) for r in db.execute("SELECT * FROM tasks ORDER BY id")]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--project",default="council")
    sub=p.add_subparsers(dest="action",required=True)
    s=sub.add_parser("init");s.add_argument("seed",type=Path)
    sub.add_parser("status")
    sub.add_parser("workspace")
    s=sub.add_parser("toggle-role");s.add_argument("role");s.add_argument("value",choices=["on","off"])
    s=sub.add_parser("register-artifact");s.add_argument("task");s.add_argument("artifact_id")
    s=sub.add_parser("handoff");s.add_argument("task");s.add_argument("worker");s.add_argument("token");s.add_argument("target_role");s.add_argument("record_file",type=Path)
    s=sub.add_parser("add");s.add_argument("task_file",type=Path)
    s=sub.add_parser("history");s.add_argument("task",nargs="?")
    s=sub.add_parser("record-scoped");s.add_argument("task");s.add_argument("record_file",type=Path)
    s=sub.add_parser("claim");s.add_argument("role");s.add_argument("worker")
    s=sub.add_parser("resume-blocked");s.add_argument("task");s.add_argument("worker");s.add_argument("recovery_file",type=Path)
    s=sub.add_parser("block");s.add_argument("task");s.add_argument("worker");s.add_argument("token");s.add_argument("record_file",type=Path)
    s=sub.add_parser("submit");s.add_argument("task");s.add_argument("worker");s.add_argument("token");s.add_argument("evidence",type=Path)
    s=sub.add_parser("review-submitted-scope");s.add_argument("task");s.add_argument("reviewer");s.add_argument("role");s.add_argument("record_file",type=Path)
    s=sub.add_parser("senior-review");s.add_argument("task");s.add_argument("reviewer");s.add_argument("candidate_head");s.add_argument("notes")
    s=sub.add_parser("review");s.add_argument("task");s.add_argument("reviewer");s.add_argument("role");s.add_argument("decision");s.add_argument("notes")
    args=p.parse_args()
    try:
        db=open_db(args.db,args.project)
        if args.action=="init": initialize(db,json.loads(args.seed.read_text()));print("initialized")
        elif args.action=="workspace": print(json.dumps(workspace_status(db),indent=2))
        elif args.action=="toggle-role": set_role_enabled(db,args.role,args.value=="on");print("role setting saved")
        elif args.action=="register-artifact": register_handoff_artifact(db,args.task,args.artifact_id);print("opaque reference registered by controller")
        elif args.action=="handoff": handoff(db,args.task,args.worker,args.token,args.target_role,json.loads(args.record_file.read_text()));print("handoff recorded; no dispatch")
        elif args.action=="status": print(json.dumps(status(db),indent=2))
        elif args.action=="add": add_task(db,json.loads(args.task_file.read_text()));print("task appended")
        elif args.action=="history": print(json.dumps(history(db,args.task),indent=2))
        elif args.action=="record-scoped": record_scoped_review(db,args.task,json.loads(args.record_file.read_text()));print("scoped review recorded (not full verification)")
        elif args.action=="claim": print(json.dumps(claim(db,args.role,args.worker),indent=2))
        elif args.action=="resume-blocked": print(json.dumps(resume_blocked_claim(db,args.task,args.worker,json.loads(args.recovery_file.read_text())),indent=2))
        elif args.action=="block": block_claim(db,args.task,args.worker,args.token,json.loads(args.record_file.read_text()));print("blocked; lease released, dependencies remain gated")
        elif args.action=="submit": submit(db,args.task,args.worker,args.token,json.loads(args.evidence.read_text()));print("submitted")
        elif args.action=="review-submitted-scope": review_submitted_scope(db,args.task,args.reviewer,args.role,json.loads(args.record_file.read_text()));print("documentary scoped review recorded; dependencies remain gated")
        elif args.action=="senior-review": senior_review(db,args.task,args.reviewer,args.candidate_head,args.notes);print("senior advisory recorded; independent QA still required")
        elif args.action=="review": review(db,args.task,args.reviewer,args.role,args.decision,args.notes);print("reviewed")
    except (QueueError,ValueError,sqlite3.Error,OSError) as e:
        p.exit(2,f"queue error: {e}\n")

if __name__=="__main__":
    main()
