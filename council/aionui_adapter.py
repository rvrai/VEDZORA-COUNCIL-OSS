"""Disabled-by-default local Designer handoff contract; no AionUi execution."""
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
import secrets,re,json,hashlib
spec=spec_from_file_location("aionui_mock_queue",Path(__file__).with_name("queue.py"))
q=module_from_spec(spec);spec.loader.exec_module(q)
UPSTREAM="e108b6b56b1a6eb99a00904878d0582f657b2908"
PROJECT="designer-synthetic"
DEFAULT={"mode":"disabled","live_runtime":False}
FIXTURE="fictional-accessible-card-v1"
# Original generic acceptance text, no external source, path or patient information.
ACCEPTANCE=("keyboard navigation","visible focus","responsive 320/390/768/1440","8px spacing","loading/error/empty states")

class AdapterError(Exception):pass

def prepare(db,task_id,worker,lease_token,artifact_ids,config=None):
    """Return mock-only structured interface, never dispatch or alter queue state."""
    config=DEFAULT if config is None else config
    if config!={"mode":"mock","live_runtime":False} or type(config.get("live_runtime")) is not bool:
        raise AdapterError("Designer adapter mock is disabled by default; live runtime unsupported")
    if not isinstance(worker,str) or not isinstance(lease_token,str):
        raise AdapterError("valid active lease required")
    if q.workspace_status(db)["project"]!=PROJECT or not q.role_enabled(db,"designer"):
        raise AdapterError("only enabled synthetic Designer project")
    if not isinstance(task_id,str) or not re.fullmatch(r"COUNCIL-UX-[0-9]{3,6}",task_id):
        raise AdapterError("explicit Designer UX task required")
    r=q.load(db,task_id)
    if r["role"]!="designer" or r["scope"]!="read_only" or r["status"]!="claimed" or r["worker"]!=worker or not secrets.compare_digest(r["lease_token"] or "",lease_token):
        raise AdapterError("matching read-only Designer task lease required")
    import time
    if r["lease_until"]<=time.time() or json.loads(r["approval_required"]):
        raise AdapterError("expired or approval-held lease")
    if not isinstance(artifact_ids,list) or not 1<=len(artifact_ids)<=10 or not all(isinstance(a,str) and re.fullmatch(r"artifact:[A-Za-z0-9_-]{1,64}",a) for a in artifact_ids) or len(set(artifact_ids))!=len(artifact_ids):
        raise AdapterError("opaque unique task refs required")
    if not all(db.execute("SELECT 1 FROM handoff_artifacts WHERE task=? AND artifact_id=?",(task_id,a)).fetchone() for a in artifact_ids):
        raise AdapterError("controller-attested refs required")
    return {"type":"designer_contract_v1","mode":"deterministic_mock","upstream_ref":UPSTREAM,"project":PROJECT,"task":task_id,
            "fixture":FIXTURE,"artifact_ids":list(artifact_ids),"acceptance":list(ACCEPTANCE),"runtime":False}

def mock_result(envelope):
    """Deterministic mock outcome only; no provider completion or QA decision."""
    if (not isinstance(envelope,dict) or set(envelope)!={"type","mode","upstream_ref","project","task","fixture","artifact_ids","acceptance","runtime"} or
        envelope["type"]!="designer_contract_v1" or envelope["mode"]!="deterministic_mock" or envelope["upstream_ref"]!=UPSTREAM or envelope["project"]!=PROJECT or envelope["fixture"]!=FIXTURE or envelope["runtime"] is not False or envelope["acceptance"]!=list(ACCEPTANCE) or
        not isinstance(envelope["task"],str) or not re.fullmatch(r"COUNCIL-UX-[0-9]{3,6}",envelope["task"]) or
        not isinstance(envelope["artifact_ids"],list) or not 1<=len(envelope["artifact_ids"])<=10 or not all(isinstance(a,str) and re.fullmatch(r"artifact:[A-Za-z0-9_-]{1,64}",a) for a in envelope["artifact_ids"]) or len(set(envelope["artifact_ids"]))!=len(envelope["artifact_ids"])):
        raise AdapterError("invalid mock contract")
    digest=hashlib.sha256(json.dumps(envelope,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return {"type":"designer_result_v1","mode":"mock_only","request_sha256":digest,"runtime":False,"decision":"not_reviewed",
            "fixture":"fictional static card design checklist","checks":[{"check":c,"result":"not_run"} for c in ACCEPTANCE],"artifact_id":"artifact:mock-"+digest[:16]}
