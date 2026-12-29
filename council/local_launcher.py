"""Private local Council controller, one foreground stdin JSON session.

No public listener, daemon, arbitrary commands, provider credentials, or project
source access. This controller never initializes/binds, claims or submits tasks.
"""
import argparse
import json
import os
import stat
import sqlite3
import sys
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec

def _load(name):
    spec=spec_from_file_location("local_launcher_"+name,Path(__file__).with_name(name+".py"))
    module=module_from_spec(spec);spec.loader.exec_module(module);return module
native=_load("native_stack")
provider=_load("local_qwen_provider")
q=native.q
MAX_REQUEST=16384
READY_SCHEMA={"type":"object","properties":{"ready":{"type":"string","enum":["ready"]}},"required":["ready"],"additionalProperties":False}
class LauncherError(Exception):pass

def _pairs(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("duplicate key")
        result[k]=v
    return result

def _json(text):
    result=json.loads(text,object_pairs_hook=_pairs)
    if type(result) is not dict:raise LauncherError("JSON object required")
    return result

def private_path(value):
    p=Path(value)
    if not p.is_absolute() or p.resolve(strict=True)!=p:
        raise LauncherError("explicit canonical private file required")
    st=p.lstat();parent=p.parent.stat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077
        or parent.st_uid!=os.getuid() or parent.st_mode&0o077):
        raise LauncherError("private owner-only file and directory required")
    return p

def _open_existing_db(path,project):
    if project not in (native.SYNTHETIC_PROJECT,native.binding.PROJECT):
        raise LauncherError("explicit supported project required")
    p=private_path(path)
    # First inspect immutable workspace identity read-only; do not initialize or
    # modify an unrelated private database on an erroneous project selection.
    probe=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)
    try:
        row=probe.execute("SELECT project FROM workspace WHERE singleton=1").fetchone()
        if not row or row[0]!=project:
            raise LauncherError("existing matching initialized project required")
    finally:probe.close()
    return q.open_db(p,project)

def _read_config(path):
    with private_path(path).open("rb") as f:raw=f.read(8193)
    if len(raw)>8192:raise LauncherError("config exceeds bound")
    return _json(raw.decode("utf-8"))

class LocalCouncil:
    def __init__(self,db,startup_id,config,approval,*,_provider=provider):
        # Production CLI never accepts injected modules; private fixtures do.
        self.db=db;self.startup_id=startup_id;self._provider=_provider
        self.config=dict(config);self.ready=False;self.artifacts_verified=False
        self.probe_attempted=False;self.probe_state="not_run"
        self._reserve()
        self.stack=native.NativeStack(db,startup_id,config,_provider.generate,approval)
        self._probe()

    def _reserve(self):
        if (not isinstance(self.startup_id,str) or not native.lifecycle.BOOT.fullmatch(self.startup_id)
            or q.workspace_status(self.db)["project"] not in (native.SYNTHETIC_PROJECT,native.binding.PROJECT)):
            raise LauncherError("exact supported project and new opaque startup ID required")
        q.begin(self.db)
        try:
            self.db.execute("CREATE TABLE IF NOT EXISTS local_launches(startup_id TEXT PRIMARY KEY)")
            if self.db.execute("SELECT 1 FROM local_launches WHERE startup_id=?",(self.startup_id,)).fetchone():
                raise LauncherError("startup ID already reserved; use a fresh startup identity")
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='stack_startups'").fetchone() and self.db.execute("SELECT 1 FROM stack_startups WHERE startup_id=?",(self.startup_id,)).fetchone():
                raise LauncherError("startup identity already used")
            self.db.execute("INSERT INTO local_launches VALUES(?)",(self.startup_id,))
            self.db.commit()
        except BaseException:self.db.rollback();raise

    def _current(self):
        row=self.db.execute("SELECT startup_id FROM stack_startups ORDER BY sequence DESC LIMIT 1").fetchone()
        if not row or row[0]!=self.startup_id:raise LauncherError("stale controller startup")

    def _probe(self):
        self._current()
        if self.probe_attempted:return
        if not any(q.role_enabled(self.db,r) for r in native.ROLES):
            self.probe_state="all_roles_off";return
        self.probe_attempted=True
        try:
            self._provider.verify_artifacts(dict(self.config))
            self.artifacts_verified=True
            self._current()
            if not any(q.role_enabled(self.db,r) for r in native.ROLES):
                self.probe_state="all_roles_off";return
            receipt=self._provider.generate(dict(self.config),"cto","synthetic",
                'Readiness probe. Return exactly {"ready":"ready"}. No task or external action.',
                max_tokens=24,require_json=True,json_schema=READY_SCHEMA)
            if (type(receipt) is not dict or set(receipt)!={"provider","model","role","scope","text","model_called","quality_verified","tools","dispatch","decision"}
                or receipt["provider"]!="local_qwen3" or receipt["model"]!=self.config["model"]
                or receipt["role"]!="cto" or receipt["scope"]!="synthetic" or receipt["model_called"] is not True
                or receipt["quality_verified"] is not False or receipt["tools"] is not False or receipt["dispatch"] is not False
                or receipt["decision"]!="not_reviewed" or _json(receipt["text"])!={"ready":"ready"}):
                raise LauncherError("invalid readiness receipt")
            self._current();self.ready=True;self.probe_state="local_probe_passed"
        except Exception:
            self.ready=False;self.probe_state="held_provider_unready"

    def status(self):
        self._current()
        result=self.stack.status()
        result["local_provider"]={"artifact_integrity_verified":self.artifacts_verified,"probe_attempted":self.probe_attempted,
                                   "probe_state":self.probe_state,"ready_for_bounded_review":self.ready}
        result["local_foreground_only"]=True
        return result

    def dispatch(self,request,*,observer=None):
        self._current()
        if type(request) is not dict:raise LauncherError("structured request required")
        action=request.get("action")
        if action=="status" and set(request)=={"action"}:return self.status()
        if action=="toggle" and set(request)=={"action","role","enabled"}:
            native.lifecycle.set_enabled(self.db,self.startup_id,request["role"],request["enabled"])
            if request["enabled"] is True and not self.probe_attempted:self._probe()
            return self.status()
        if action=="review_assigned" and set(request)=={"action","role","task_id","worker","lease","attempt","context","registry"}:
            if not self.ready:raise LauncherError("local provider readiness held")
            return self.stack.review_assigned(request["role"],request["task_id"],request["worker"],request["lease"],
                                              request["attempt"],request["context"],request["registry"],**({"observer":observer} if observer is not None else {}))
        raise LauncherError("unsupported request")

def main():
    ap=argparse.ArgumentParser(description="Private foreground Council; no daemon or website deployment")
    ap.add_argument("--db",required=True);ap.add_argument("--project",required=True)
    ap.add_argument("--config",required=True);ap.add_argument("--approval",required=True);ap.add_argument("--startup-id",required=True)
    args=ap.parse_args()
    db=None
    try:
        cfg=_read_config(args.config);approval=_read_config(args.approval)
        db=_open_existing_db(args.db,args.project)
        council=LocalCouncil(db,args.startup_id,cfg,approval)
        print(json.dumps({"ok":True,"status":council.status()},separators=(",",":")),flush=True)
        while True:
            line=sys.stdin.buffer.readline(MAX_REQUEST+1)
            if not line:break
            if len(line)>MAX_REQUEST:
                print('{"ok":false,"error":"request too large"}',flush=True);break
            try:
                request=_json(line.decode("utf-8"))
                if request=={"action":"quit"}:break
                result=council.dispatch(request)
                print(json.dumps({"ok":True,"result":result},separators=(",",":")),flush=True)
            except Exception:
                print('{"ok":false,"error":"request rejected or held"}',flush=True)
        return 0
    except Exception:
        print('{"ok":false,"error":"private startup rejected or held"}',flush=True);return 1
    finally:
        if db is not None:db.close()
if __name__=="__main__":raise SystemExit(main())
