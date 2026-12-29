"""AionCore 0.2.2 authenticated, read-only context preflight (not agent execution)."""
import socket
import time
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec

_spec = spec_from_file_location("designer_contract_for_core", Path(__file__).with_name("aionui_adapter.py"))
designer = module_from_spec(_spec)
_spec.loader.exec_module(designer)
CORE_REF = "47e66d0d151123e973b3fd1e77afcb5671b3f8c5"
PATH = "/api/runtime/team-tools/context"
MAX_BODY = 65536
MAX_HEADERS = 16384
DEADLINE_SECONDS = 3
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
TOKEN = re.compile(r"[!-~]{1,4096}")

class CoreError(Exception):
    """Fixed error text; no token or response data."""

@dataclass(frozen=True)
class Session:
    base_url: str
    user_id: str = field(repr=False)
    conversation_id: str = field(repr=False)
    runtime_token: str = field(repr=False)
    team_id: str = field(repr=False)
    slot_id: str = field(repr=False)
    isolated_runtime_approved: bool = False

def _port(cfg):
    if type(cfg) is not Session or cfg.isolated_runtime_approved is not True:
        raise CoreError("isolated runtime not approved")
    # Canonical numeric loopback only, no URL credentials, paths, redirects or DNS.
    if not isinstance(cfg.base_url, str) or not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", cfg.base_url):
        raise CoreError("explicit numeric loopback URL required")
    port = urlsplit(cfg.base_url).port
    if not all(isinstance(v, str) and ID.fullmatch(v) for v in (cfg.user_id,cfg.conversation_id,cfg.team_id,cfg.slot_id)):
        raise CoreError("explicit session identities required")
    if not isinstance(cfg.runtime_token,str) or not TOKEN.fullmatch(cfg.runtime_token):
        raise CoreError("explicit runtime token required")
    return port

def _unique_pairs(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = val
    return result

def _remaining(deadline):
    remaining=deadline-time.monotonic()
    if remaining <= 0:
        raise CoreError("Core context deadline exceeded")
    return remaining

def _exchange(cfg, port):
    """Fixed HTTP/1.1 request over direct loopback, bounded whole exchange."""
    deadline=time.monotonic()+DEADLINE_SECONDS
    request=(f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
             f"x-aionui-user-id: {cfg.user_id}\r\n"
             f"x-aionui-conversation-id: {cfg.conversation_id}\r\n"
             f"x-aionui-runtime-token: {cfg.runtime_token}\r\n"
             "Accept: application/json\r\nConnection: close\r\n\r\n").encode("ascii")
    # No HTTP client or debug machinery; no proxy, DNS or redirect.
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as conn:
        conn.settimeout(_remaining(deadline))
        conn.connect(("127.0.0.1",port))
        conn.settimeout(_remaining(deadline))
        conn.sendall(request)
        def receive(n):
            conn.settimeout(_remaining(deadline))
            chunk=conn.recv(n)
            _remaining(deadline)
            return chunk
        buf=bytearray()
        while b"\r\n\r\n" not in buf:
            if len(buf)>=MAX_HEADERS:
                raise CoreError("Core response headers too large")
            chunk=receive(min(4096,MAX_HEADERS-len(buf)))
            if not chunk:
                raise CoreError("Premature Core response EOF")
            buf.extend(chunk)
        header,body=bytes(buf).split(b"\r\n\r\n",1)
        lines=header.decode("ascii").split("\r\n")
        if not re.fullmatch(r"HTTP/1\.[01] 200(?: [ -~]*)?",lines[0]):
            raise CoreError("Core context rejected")
        headers={}
        for line in lines[1:]:
            name,sep,value=line.partition(":")
            if not sep or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+",name) or any(ord(ch)<32 and ch!="\t" or ord(ch)==127 for ch in value):
                raise CoreError("Invalid Core response framing")
            name=name.lower()
            if name in headers:
                raise CoreError("Duplicate Core response header")
            headers[name]=value.strip()
        if "transfer-encoding" in headers or "content-encoding" in headers:
            raise CoreError("Unsupported Core response framing")
        length=headers.get("content-length","")
        if not re.fullmatch(r"0|[1-9][0-9]{0,5}",length):
            raise CoreError("Explicit bounded content length required")
        size=int(length)
        if size>MAX_BODY or len(body)>size or headers.get("content-type","").split(";",1)[0].strip().lower()!="application/json":
            raise CoreError("Invalid Core response framing")
        body=bytearray(body)
        while len(body)<size:
            chunk=receive(min(4096,size-len(body)))
            if not chunk:
                raise CoreError("Premature Core response EOF")
            body.extend(chunk)
        # Connection: close is part of this intentionally restricted protocol.
        # Verify EOF and reject any additional bytes, under the same deadline.
        if receive(1):
            raise CoreError("Unexpected extra Core response bytes")
        _remaining(deadline)
        return bytes(body)

def context(cfg=None):
    """Only the upstream Team Context GET; no tool call, provider, discovery or redirects."""
    try:
        port = _port(cfg)
        body=json.loads(_exchange(cfg,port),object_pairs_hook=_unique_pairs)
        if type(body) is not dict or body.get("success") is not True or body.get("error") is not None:
            raise CoreError("Core context rejected")
        meta=body.get("meta")
        data=body.get("data")
        if (type(meta) is not dict or type(meta.get("schema_version")) is not int or meta["schema_version"]!=1
            or meta.get("command")!="team context" or type(data) is not dict
            or data.get("in_team") is not True or data.get("conversation_id")!=cfg.conversation_id
            or data.get("team_id")!=cfg.team_id or data.get("slot_id")!=cfg.slot_id
            or data.get("role")!="teammate" or data.get("transport") not in ("mcp","cli_assumed")
            or type(data.get("allowed_tools")) is not list
            or not all(isinstance(t,str) for t in data["allowed_tools"])):
            raise CoreError("Core session mismatch")
    except (ValueError,TypeError,OSError,CoreError):
        raise CoreError("Core read-only context unavailable or invalid") from None
    # Deliberately do not echo upstream identity, names, allowed tool details or raw response.
    return {"core_ref":CORE_REF,"context_verified":True,"transport":"read_only_get",
            "model_called":False,"agent_executed":False,"approval":False}

def prepare_handoff(db, task_id, worker, lease_token, artifact_ids, cfg=None):
    """Verify local synthetic UX lease and explicit Core context; no remote handoff or task mutation."""
    envelope=designer.prepare(db,task_id,worker,lease_token,artifact_ids,{"mode":"mock","live_runtime":False})
    outcome=context(cfg)
    # Recheck local eligibility after network read; no local mutation. No output is sent to Core.
    designer.prepare(db,task_id,worker,lease_token,artifact_ids,{"mode":"mock","live_runtime":False})
    return {"type":"designer_core_preflight_v1","task":envelope["task"],"artifact_ids":envelope["artifact_ids"],
            "acceptance":envelope["acceptance"],"context":outcome,"decision":"not_reviewed","dispatch":False}
