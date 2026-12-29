"""Bounded source-only role bridge, never starts upstream code or contacts a provider."""
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
import shutil, re, secrets, time, json
spec=spec_from_file_location("role_bridge_queue",Path(__file__).with_name("queue.py"))
q=module_from_spec(spec);spec.loader.exec_module(q)
PROJECT="integration-synthetic"
PIN={"designer":"e108b6b56b1a6eb99a00904878d0582f657b2908","security_specialist":"d839e0ab97f554c7b8ad0b16173def499bd24d5f"}
EXECUTABLES={"designer":("aioncore","aionui","bun","ollama"),"security_specialist":("decepticon","docker","ollama")}
KINDS={"designer":{"accessibility_review","design_handoff"},"security_specialist":{"trust_boundary_review","defensive_source_triage"}}
DEFAULT={"mode":"disabled","runtime":False}
class BridgeError(Exception):pass

def preflight():
    """Presence only: no executable calls, path disclosure, credential probing or network."""
    return {role:{"upstream_ref":PIN[role],"executable_present":{name:bool(shutil.which(name)) for name in names},
                  "runtime_ready":False,"verified_runtime":False,
                  "holds":["audited dependencies and notices","verified isolated local model and host controls","exact approved upstream task protocol","explicit bounded runtime approval"]}
            for role,names in EXECUTABLES.items()}

def submit_source_handoff(db,task_id,worker,token,role,report,config=None):
    """Record an actual local handoff of controller-attested source-only references.

    No content/evidence dereference, no dispatch, no upstream output or QA claim.
    This prototype is deliberately synthetic-project-only.
    """
    config=DEFAULT if config is None else config
    if config!={"mode":"source_only","runtime":False} or config.get("runtime") is not False:
        raise BridgeError("source bridge disabled by default; live runtime unsupported")
    if not isinstance(role,str) or role not in PIN or q.workspace_status(db)["project"]!=PROJECT or not q.role_enabled(db,role):
        raise BridgeError("enabled synthetic role required")
    if not isinstance(task_id,str) or not isinstance(worker,str) or not isinstance(token,str):
        raise BridgeError("matching active lease required")
    pattern="COUNCIL-UX-[0-9]{3,6}" if role=="designer" else "COUNCIL-SEC-[0-9]{3,6}"
    if not re.fullmatch(pattern,task_id):raise BridgeError("explicit role task required")
    r=q.load(db,task_id)
    if r["role"]!=role or r["scope"]!="read_only" or r["status"]!="claimed" or r["worker"]!=worker or not secrets.compare_digest(r["lease_token"] or "",token) or r["lease_until"]<=time.time() or json.loads(r["approval_required"]):
        raise BridgeError("matching read-only nonapproval lease required")
    if not isinstance(report,dict) or set(report)!={"kind","origin","upstream_ref","artifact_ids"} or report["origin"]!="operator_source_only" or report["upstream_ref"]!=PIN[role] or not isinstance(report["kind"],str) or report["kind"] not in KINDS[role]:
        raise BridgeError("bounded source-only report schema required")
    refs=report["artifact_ids"]
    if not isinstance(refs,list) or not 1<=len(refs)<=10 or not all(isinstance(a,str) and re.fullmatch(r"artifact:[A-Za-z0-9_-]{1,64}",a) for a in refs) or len(set(refs))!=len(refs):
        raise BridgeError("opaque unique references required")
    # Actual queue controller registry and active lease are rechecked atomically by handoff.
    q.handoff(db,task_id,worker,token,"tester",{"summary":"Operator source-only "+report["kind"]+" ("+role+")","artifact_ids":refs,"next_action":"Independent source review; external runtime and full checks not run"},require_source_enabled=True)
    return {"recorded":True,"kind":report["kind"],"origin":"operator_source_only","runtime":False,"dispatch":False,"decision":"not_reviewed","recipient":"tester"}
