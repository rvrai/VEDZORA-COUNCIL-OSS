"""Unified startup intent for optional Council roles; no runtime execution."""
import json
import re
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
_spec=spec_from_file_location("lifecycle_queue",Path(__file__).with_name("queue.py"))
q=module_from_spec(_spec);_spec.loader.exec_module(q)
ROLES=("designer","security_specialist")
ENGINE={"designer":"AionUi/AionCore","security_specialist":"Decepticon"}
HOLDS={"designer":["isolated authorized Core runtime","verified bounded provider and session"],
       "security_specialist":["isolated authorized Decepticon runtime","verified defensive source-only scope and provider"]}
BOOT=re.compile(r"[A-Za-z0-9_-]{1,64}")

class LifecycleError(Exception):pass

def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS stack_startups(
        startup_id TEXT PRIMARY KEY, desired TEXT NOT NULL,
        sequence INTEGER NOT NULL UNIQUE)""")

def _state(db,startup_id):
    row=db.execute("SELECT desired FROM stack_startups WHERE startup_id=?",(startup_id,)).fetchone()
    if not row:raise LifecycleError("unified startup not recorded")
    initial=json.loads(row[0])
    current={r:q.role_enabled(db,r) for r in ROLES}
    return {"project":q.workspace_status(db)["project"],"startup_id":startup_id,
            "roles":{r:{"engine":ENGINE[r],"desired_enabled":current[r],
                        "startup_start_requested":initial[r],
                        "start_requested":current[r],
                        "stop_requested":not current[r],
                        "state":"held_runtime" if current[r] else "off_runtime_unverified",
                        "runtime_ready":False,"runtime_observation":"not_verified",
                        "dispatch":False,"holds":list(HOLDS[r]) if current[r] else []}
                     for r in ROLES},
            "actual_start_attempted":False,"actual_stop_attempted":False}

def start_stack(db,startup_id):
    """Single controller bootstrap for both engines, idempotent per exact startup ID.

    Records intent/preflight, never launches a process or calls a provider.
    A verified runtime service must consume this intent separately. No automatic dispatch.
    """
    if not isinstance(startup_id,str) or not BOOT.fullmatch(startup_id):
        raise LifecycleError("explicit opaque startup identity required")
    q.begin(db)
    try:
        _schema(db)
        row=db.execute("SELECT 1 FROM stack_startups WHERE startup_id=?",(startup_id,)).fetchone()
        if not row:
            desired={r:q.role_enabled(db,r) for r in ROLES}
            seq=db.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM stack_startups").fetchone()[0]
            db.execute("INSERT INTO stack_startups VALUES(?,?,?)",(startup_id,json.dumps(desired,sort_keys=True),seq))
            q.event(db,"workspace","stack_startup_preflight","controller",
                    {"startup_id":startup_id,"desired":desired,"runtime_ready":False,"actual_start_attempted":False})
        result=_state(db,startup_id)
        db.commit()
        return result
    except BaseException:
        db.rollback();raise

def status(db,startup_id):
    """No new initialization, no role mutation; report current persistent desired state."""
    q.begin(db)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stack_startups'").fetchone():
            raise LifecycleError("unified startup not recorded")
        result=_state(db,startup_id);db.commit();return result
    except BaseException:
        db.rollback();raise

def set_enabled(db,startup_id,role,enabled):
    """Existing owner/controller role toggle; a stop request is not a stop result."""
    if role not in ROLES or type(enabled) is not bool:
        raise LifecycleError("explicit optional role toggle required")
    # Use one transaction for startup validity and toggle. Preserve existing queue semantics:
    # disable prevents NEW claims while any already leased work remains intact.
    q.begin(db)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stack_startups'").fetchone():
            raise LifecycleError("unified startup not recorded")
        _state(db,startup_id)
        latest=db.execute("SELECT startup_id FROM stack_startups ORDER BY sequence DESC LIMIT 1").fetchone()
        if latest[0]!=startup_id:
            raise LifecycleError("stale startup cannot change desired state")
        old=q.role_enabled(db,role)
        if old!=enabled:
            db.execute("UPDATE role_toggles SET enabled=? WHERE role=?",(int(enabled),role))
            q.event(db,"workspace","role_toggle","controller",{"role":role,"from":old,"to":enabled,"runtime_stop_requested":not enabled})
        result=_state(db,startup_id)
        db.commit()
        return result
    except BaseException:
        db.rollback();raise
