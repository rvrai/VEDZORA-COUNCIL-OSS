"""Deterministic, controller-mediated advisory disagreements, no dispatch or approvals."""
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
import hashlib,json,re,secrets,time
sp=spec_from_file_location("debate_queue",Path(__file__).with_name("queue.py"))
q=module_from_spec(sp);sp.loader.exec_module(q)
PROJECT="disagreement-synthetic"
TOPICS={"implementation","design","evidence","policy","security"}
STANCES={"support","oppose","needs_evidence"}
MAX_ROUNDS=2
DEADLINE_SECONDS=900
class DebateError(Exception):pass

def setup(db):
    db.executescript("""
CREATE TABLE IF NOT EXISTS disagreements(
 task TEXT PRIMARY KEY, topic TEXT NOT NULL, round INTEGER NOT NULL,
 deadline REAL NOT NULL, status TEXT NOT NULL, escalation TEXT,
 task_status TEXT NOT NULL, task_worker TEXT NOT NULL, task_role TEXT NOT NULL, task_attempt INTEGER NOT NULL, lease_fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS disagreement_participants(
 task TEXT NOT NULL, worker TEXT NOT NULL, role TEXT NOT NULL, token_hash TEXT NOT NULL,
 PRIMARY KEY(task,worker), UNIQUE(task,role)
);
CREATE TABLE IF NOT EXISTS disagreement_positions(
 task TEXT NOT NULL, round INTEGER NOT NULL, worker TEXT NOT NULL, stance TEXT NOT NULL,
 refs TEXT NOT NULL, signature TEXT NOT NULL,
 PRIMARY KEY(task,round,worker), UNIQUE(task,worker,signature)
);
""")
def digest(token):return hashlib.sha256(token.encode()).hexdigest()
def ensure_project(db):
    if q.workspace_status(db)["project"]!=PROJECT:raise DebateError("synthetic disagreement project required")
def task_binding(task):
    if task["status"]=="claimed":
        if not task["worker"] or not task["lease_token"] or task["lease_until"] is None or task["lease_until"]<=time.time():
            return None
        fingerprint=digest(task["lease_token"])
    elif task["status"]=="submitted" and task["worker"]:
        fingerprint=None
    else:return None
    return (task["status"],task["worker"],task["role"],task["attempts"],fingerprint)

def current_binding_valid(db,row):
    actual=task_binding(q.load(db,row["task"]))
    expected=(row["task_status"],row["task_worker"],row["task_role"],row["task_attempt"],row["lease_fingerprint"])
    return actual==expected

def stale_escalate(db,row):
    db.execute("UPDATE disagreements SET status='escalated',escalation='owner' WHERE task=?",(row["task"],))
    q.event(db,row["task"],"disagreement_escalated","controller",{"topic":row["topic"],"reason":"stale_task_binding","target_role":"owner","approval":False,"dispatch":False})
    return {"status":"escalated","target_role":"owner"}

def protected_task(task):
    return task["role"]=="security_specialist" or task["id"].startswith("COUNCIL-SEC-") or bool(json.loads(task["approval_required"]))

def open_disagreement(db,task_id,topic,participants):
    """Controller authorizes exact participants, returns ephemeral per-participant tokens."""
    ensure_project(db);setup(db)
    if not isinstance(topic,str) or topic not in TOPICS or not isinstance(participants,list) or not 2<=len(participants)<=3 or not all(isinstance(p,dict) and set(p)=={"worker","role"} and isinstance(p["worker"],str) and isinstance(p["role"],str) and p["role"] in q.ROLES for p in participants):
        raise DebateError("bounded topic and two or three assigned roles required")
    if len({p["worker"] for p in participants})!=len(participants) or len({p["role"] for p in participants})!=len(participants):
        raise DebateError("distinct workers and distinct roles required")
    q.begin(db)
    try:
        task=q.load(db,task_id)
        if protected_task(task) and topic not in {"policy","security"}:
            raise DebateError("protected task requires protected topic")
        binding=task_binding(task)
        if binding is None or {"worker":task["worker"],"role":task["role"]} not in participants:
            raise DebateError("actual claimed/submitted task participant required")
        if db.execute("SELECT 1 FROM disagreements WHERE task=?",(task_id,)).fetchone():
            raise DebateError("one bounded disagreement per task")
        if not all(q.role_enabled(db,p["role"]) for p in participants):
            raise DebateError("disabled role")
        tokens={}
        for p in participants:
            q.worker_ok(p["worker"]);q.security_role_guard(db,p["worker"],p["role"])
            token=secrets.token_urlsafe(32);tokens[p["worker"]]=token
            db.execute("INSERT INTO disagreement_participants VALUES(?,?,?,?)",(task_id,p["worker"],p["role"],digest(token)))
        db.execute("INSERT INTO disagreements VALUES(?,?,1,?,'open',NULL,?,?,?,?,?)",(task_id,topic,time.time()+DEADLINE_SECONDS,*binding))
        q.event(db,task_id,"disagreement_opened","controller",{"topic":topic,"participants":[{"worker":p["worker"],"role":p["role"]} for p in participants],"max_rounds":MAX_ROUNDS,"deadline_seconds":DEADLINE_SECONDS,"authority":False})
        db.commit();return tokens
    except BaseException:db.rollback();raise
def load(db,task_id):
    row=db.execute("SELECT * FROM disagreements WHERE task=?",(task_id,)).fetchone()
    if row is None:raise DebateError("unknown disagreement")
    return row
def escalate(db,row,reason):
    roles={r[0] for r in db.execute("SELECT role FROM disagreement_participants WHERE task=?",(row["task"],))}
    target="owner" if row["topic"] in {"policy","security"} or protected_task(q.load(db,row["task"])) or "cto" in roles else "distinct_cto"
    db.execute("UPDATE disagreements SET status='escalated',escalation=? WHERE task=?",(target,row["task"]))
    q.event(db,row["task"],"disagreement_escalated","controller",{"topic":row["topic"],"reason":reason,"target_role":target,"approval":False,"dispatch":False})
    return {"status":"escalated","target_role":target}
def record_position(db,task_id,worker,token,topic,stance,artifact_ids):
    ensure_project(db);setup(db)
    if not isinstance(worker,str) or not isinstance(token,str) or not isinstance(topic,str) or topic not in TOPICS or not isinstance(stance,str) or stance not in STANCES or not isinstance(artifact_ids,list) or not 1<=len(artifact_ids)<=10 or not all(isinstance(a,str) and re.fullmatch(r"artifact:[A-Za-z0-9_-]{1,64}",a) for a in artifact_ids) or len(set(artifact_ids))!=len(artifact_ids):
        raise DebateError("bounded structured position and opaque refs required")
    q.begin(db)
    try:
        row=load(db,task_id);p=db.execute("SELECT * FROM disagreement_participants WHERE task=? AND worker=?",(task_id,worker)).fetchone()
        if not p or not secrets.compare_digest(p["token_hash"],digest(token)) or not q.role_enabled(db,p["role"]):
            raise DebateError("authorized enabled participant required")
        if row["status"]!="open" or topic!=row["topic"]:
            raise DebateError("closed or off-topic disagreement")
        if not current_binding_valid(db,row):
            result=stale_escalate(db,row);db.commit();return result
        if time.time()>=row["deadline"]:
            result=escalate(db,row,"deadline");db.commit();return result
        if not all(db.execute("SELECT 1 FROM handoff_artifacts WHERE task=? AND artifact_id=?",(task_id,a)).fetchone() for a in artifact_ids):
            raise DebateError("unregistered or cross-task artifact")
        refs=json.dumps(sorted(artifact_ids),separators=(",",":"))
        sig=digest(stance+":"+refs)
        if db.execute("SELECT 1 FROM disagreement_positions WHERE task=? AND worker=? AND (round=? OR signature=?)",(task_id,worker,row["round"],sig)).fetchone():
            raise DebateError("one position per round and no repeated claim")
        db.execute("INSERT INTO disagreement_positions VALUES(?,?,?,?,?,?)",(task_id,row["round"],worker,stance,refs,sig))
        q.event(db,task_id,"disagreement_position",worker,{"topic":topic,"round":row["round"],"stance":stance,"artifact_ids":json.loads(refs),"authority":False})
        db.commit();return {"status":"recorded","round":row["round"]}
    except BaseException:db.rollback();raise
def advance(db,task_id):
    """Controller checks measured round completion; no model, no auto implementation."""
    ensure_project(db);setup(db);q.begin(db)
    try:
        row=load(db,task_id)
        if row["status"]!="open":raise DebateError("closed disagreement")
        if not current_binding_valid(db,row):
            result=stale_escalate(db,row);db.commit();return result
        if time.time()>=row["deadline"]:
            result=escalate(db,row,"deadline");db.commit();return result
        if not all(q.role_enabled(db,p[0]) for p in db.execute("SELECT role FROM disagreement_participants WHERE task=?",(task_id,))):
            db.execute("UPDATE disagreements SET status='escalated',escalation='owner' WHERE task=?",(task_id,))
            q.event(db,task_id,"disagreement_escalated","controller",{"topic":row["topic"],"reason":"participant_disabled","target_role":"owner","approval":False,"dispatch":False})
            db.commit();return {"status":"escalated","target_role":"owner"}
        n=db.execute("SELECT COUNT(*) FROM disagreement_participants WHERE task=?",(task_id,)).fetchone()[0]
        positions=db.execute("SELECT stance FROM disagreement_positions WHERE task=? AND round=?",(task_id,row["round"])).fetchall()
        if len(positions)!=n:raise DebateError("round not complete; wait or expire")
        values={x[0] for x in positions}
        # Policy/security discussion always requires owner; advisory agreement never clears authority.
        if row["topic"] in {"policy","security"} or protected_task(q.load(db,task_id)):
            result=escalate(db,row,"protected_topic")
        elif len(values)==1 and "needs_evidence" not in values:
            db.execute("UPDATE disagreements SET status='agreement_recorded' WHERE task=?",(task_id,))
            q.event(db,task_id,"disagreement_agreement","controller",{"stance":next(iter(values)),"approval":False,"dispatch":False})
            result={"status":"agreement_recorded","approval":False}
        elif row["round"]>=MAX_ROUNDS:
            result=escalate(db,row,"round_limit")
        else:
            db.execute("UPDATE disagreements SET round=round+1 WHERE task=?",(task_id,))
            q.event(db,task_id,"disagreement_round","controller",{"round":row["round"]+1,"approval":False})
            result={"status":"open","round":row["round"]+1}
        db.commit();return result
    except BaseException:db.rollback();raise
def status(db,task_id):
    ensure_project(db);setup(db);r=load(db,task_id)
    return {"task":r["task"],"topic":r["topic"],"round":r["round"],"status":r["status"],"escalation":r["escalation"],"deadline":r["deadline"],"approval":False}
