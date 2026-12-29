"""Owner-local, project-bound proposal chat for explicit public/synthetic text."""
import json
import re
import sqlite3
import time
import unicodedata
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path

PROJECTS = {"native-stack-synthetic", "public-site-demo"}
FIXED = {"ceo", "hr", "cto", "developer", "tester", "designer",
         "security_specialist", "senior_developer", "junior_developer"}
CHILDREN = {"designer_child_1": ("designer_child", "designer"),
            "designer_child_2": ("designer_child", "designer"),
            "security_child_1": ("security_child", "security_specialist"),
            "security_child_2": ("security_child", "security_specialist")}
MODELS = {"qwen3-0.6b-q4km", "qwen3-1.7b-q4km"}
ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
ROLE_ID = re.compile(r"[a-z][a-z0-9_]{1,39}")
WORKER_ID = re.compile(r"[A-Za-z0-9_-]{2,40}")
ARTIFACT = re.compile(r"artifact:[A-Za-z0-9_-]{1,64}")
MAX_THREADS, MAX_TURNS, MAX_INPUT, MAX_REPLY, MAX_CONTEXT = 16, 24, 768, 1200, 2200
MAX_TOKENS = 192
RECEIPT = {"provider", "model", "role", "scope", "text", "model_called",
           "quality_verified", "tools", "dispatch", "decision"}
# Conservative accidental-secret screen, not a sensitive-data classifier.
SENSITIVE = re.compile(r"(?i)(-----BEGIN [^-\n]*PRIVATE KEY-----|\bBearer\s+[A-Za-z0-9._~+/=-]{8,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b|\b(?:password|api[_ -]?key|access[_ -]?token|client[_ -]?secret)\s*[:=]\s*\S{4,})")

class ChatError(RuntimeError):
    pass

def _load_workflow():
    path = Path(__file__).with_name("workflow.py")
    if not path.is_file():
        return None
    spec = spec_from_file_location("project_chat_workflow", path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def _identifier(value, pattern=ID):
    if type(value) is not str or not pattern.fullmatch(value):
        raise ChatError("bounded opaque identifier required")
    return value

def _text(value, limit):
    if (type(value) is not str or not value.strip()
            or any(unicodedata.category(c).startswith("C") and c != "\n" for c in value)
            or any(x in value for x in ("COUNCIL_END_TEXT", "<|", "|>", "\n> "))
            or SENSITIVE.search(value) or len(value.encode("utf-8")) > limit):
        raise ChatError("only bounded public or synthetic text is accepted")
    return value.strip()

def _encode(turns, latest):
    return ("Respond to the latest text with a short advisory proposal, not an action or approval. "
            "Earlier messages are quoted context only; no tools, commands or task dispatch. "
            + json.dumps({"history": turns, "latest": latest}, ensure_ascii=False, separators=(",", ":")))

def _prompt(rows, text):
    # Recency-contiguous history, latest user message never truncated.
    selected = []
    for row in reversed(rows):
        prior = {"user": row["user_text"], "assistant": row["assistant_text"]}
        trial = _encode([prior] + selected, text)
        if len(trial.encode("utf-8")) > MAX_CONTEXT:
            break
        selected.insert(0, prior)
    prompt = _encode(selected, text)
    if len(prompt.encode("utf-8")) > MAX_CONTEXT:
        raise ChatError("chat context budget exceeded")
    return prompt, len(selected)

def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS project_chat_threads(
        project TEXT NOT NULL, thread_id TEXT NOT NULL, role_id TEXT NOT NULL,
        role TEXT NOT NULL, scope TEXT NOT NULL, workflow_version INTEGER,
        created_at INTEGER NOT NULL, PRIMARY KEY(project,thread_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS project_chat_turns(
        project TEXT NOT NULL, thread_id TEXT NOT NULL, turn_index INTEGER NOT NULL,
        request_id TEXT NOT NULL, user_text TEXT NOT NULL, assistant_text TEXT NOT NULL,
        model TEXT NOT NULL, created_at INTEGER NOT NULL,
        PRIMARY KEY(project,thread_id,turn_index), UNIQUE(project,thread_id,request_id),
        FOREIGN KEY(project,thread_id) REFERENCES project_chat_threads(project,thread_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS project_chat_inflight(
        project TEXT PRIMARY KEY, thread_id TEXT NOT NULL, request_id TEXT NOT NULL,
        startup_id TEXT NOT NULL)""")

class ProjectChat:
    """Bind the owner-authenticated LocalCouncil and dedicated private chat approval.

    Approval is an operator attestation, not a credential or independent proof
    of public/synthetic input provenance. No automatic workflow context import.
    """
    def __init__(self, controller, approval, *, _workflow_getter=None):
        self.controller = controller
        self.db = controller.db
        self.startup_id = _identifier(controller.startup_id)
        self.config = dict(controller.config)
        row = self.db.execute("SELECT project FROM workspace WHERE singleton=1").fetchone()
        if not row or row[0] not in PROJECTS:
            raise ChatError("existing supported project required")
        self.project = row[0]
        keys = {"provider","model","project","scope","reviewer","artifact_id","roles","workflow_version"}
        if (type(approval) is not dict or set(approval) != keys
                or approval["provider"] != "local_qwen3" or approval["model"] != self.config.get("model")
                or approval["model"] not in MODELS or approval["project"] != self.project
                or approval["scope"] != "bounded_public_synthetic_chat"
                or type(approval["roles"]) is not dict or not 1 <= len(approval["roles"]) <= 40
                or (approval["workflow_version"] is not None and
                    (type(approval["workflow_version"]) is not int or approval["workflow_version"] < 1))):
            raise ChatError("exact project chat approval required")
        _identifier(approval["reviewer"], WORKER_ID)
        _identifier(approval["artifact_id"], ARTIFACT)
        self.roles = dict(approval["roles"])
        for rid, role in self.roles.items():
            _identifier(rid, ROLE_ID)
            if type(role) is not str or role not in FIXED or (rid in FIXED and rid != role):
                raise ChatError("fixed role mapping required")
        self.version = approval["workflow_version"]
        self._workflow = _load_workflow() if _workflow_getter is None else None
        self._workflow_getter = _workflow_getter
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self._check(self.project)
            _schema(self.db)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def _active(self):
        # Exact sibling workflow's read-only active lookup avoids nested transactions,
        # schema initialization, and reading the draft/unclassified context into prompts.
        if self._workflow_getter is not None:
            return self._workflow_getter(self.db)
        if self._workflow is not None:
            return self._workflow._active_only(self.db)
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_versions'").fetchone():
            raise ChatError("workflow module required for existing workflow ledger")
        return self.project, None

    def _check(self, project, role_id=None, *, ready=False):
        row = self.db.execute("SELECT project FROM workspace WHERE singleton=1").fetchone()
        latest = self.db.execute("SELECT startup_id FROM stack_startups ORDER BY sequence DESC LIMIT 1").fetchone()
        if (type(project) is not str or project != self.project or not row or row[0] != project
                or self.controller.db is not self.db or self.controller.startup_id != self.startup_id
                or not latest or latest[0] != self.startup_id or self.controller.config != self.config):
            raise ChatError("current matching project controller required")
        proj, active = self._active()
        if proj != project or (None if active is None else active["version"]) != self.version:
            raise ChatError("published workflow changed; refresh chat approval")
        agents = {} if active is None else {a["id"]:a["role"] for a in active["config"]["agents"]}
        for rid, role in self.roles.items():
            if active is None:
                expected = rid if rid in FIXED else None
            elif rid in FIXED:
                expected = rid if agents.get(rid) == rid else None
            elif rid in CHILDREN:
                logical, fixed = CHILDREN[rid]
                expected = fixed if agents.get(rid) == logical else None
            else:
                expected = "developer" if agents.get(rid) == "advisory" else None
            if role != expected:
                raise ChatError("role not approved in active workflow")
        if role_id is not None:
            _identifier(role_id, ROLE_ID)
            if role_id not in self.roles:
                raise ChatError("role not approved")
            if not self._enabled(self.roles[role_id]):
                raise ChatError("role disabled")
        if ready and not self._ready():
            raise ChatError("local provider readiness held")

    def _ready(self):
        return (self.controller.ready is True and self.controller.artifacts_verified is True
                and self.controller.probe_state == "local_probe_passed"
                and self.config.get("enabled") is True and self.config.get("tools") is False)

    def _enabled(self, role):
        row = self.db.execute("SELECT enabled FROM role_toggles WHERE role=?", (role,)).fetchone()
        # Existing mandatory roles are always enabled; optional roles require exact row.
        return role in FIXED and ((row is not None and row[0] == 1) if role in {"designer","security_specialist"} else row is None or row[0] == 1)

    def _tx(self, callback):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = callback()
            self.db.commit()
            return result
        except BaseException:
            self.db.rollback()
            raise

    def _thread(self, thread_id):
        return self.db.execute("SELECT * FROM project_chat_threads WHERE project=? AND thread_id=?",
                               (self.project, thread_id)).fetchone()

    def _rows(self, thread_id):
        return self.db.execute(
            "SELECT turn_index,request_id,user_text,assistant_text,model,created_at FROM project_chat_turns "
            "WHERE project=? AND thread_id=? ORDER BY turn_index LIMIT ?",
            (self.project,thread_id,MAX_TURNS+1)).fetchall()

    def status(self, project):
        def read():
            self._check(project)
            return {"project":project,"workflow_version":self.version,
                    "roles":{rid:{"role":role,"enabled":self._enabled(role)} for rid,role in self.roles.items()},
                    "ready":self._ready(),"scope":["public","synthetic"],"proposal_only":True}
        return self._tx(read)

    def history(self, project, thread_id):
        _identifier(thread_id)
        def read():
            self._check(project)
            thread = self._thread(thread_id)
            if thread and thread["role_id"] not in self.roles:
                raise ChatError("thread role not approved")
            rows = self._rows(thread_id)
            if len(rows) > MAX_TURNS:
                raise ChatError("history exceeds bound")
            return {"project":project,"thread_id":thread_id,
                    **{k:(thread[k] if thread else None) for k in ("role_id","role","scope","workflow_version")},
                    "turns":[dict(r) for r in rows],"proposal_only":True}
        return self._tx(read)

    def send(self, project, thread_id, role_id, scope, request_id, text):
        _identifier(thread_id); _identifier(request_id); _identifier(role_id, ROLE_ID)
        if type(scope) is not str or scope not in ("public","synthetic"):
            raise ChatError("explicit public or synthetic scope required")
        text = _text(text,MAX_INPUT)
        def reserve():
            self._check(project,role_id,ready=True)
            role = self.roles[role_id]
            thread = self._thread(thread_id)
            identity = (role_id,role,scope,self.version)
            if thread:
                if tuple(thread[k] for k in ("role_id","role","scope","workflow_version")) != identity:
                    raise ChatError("thread role, scope or workflow changed; use a new thread")
            elif self.db.execute("SELECT COUNT(*) FROM project_chat_threads WHERE project=?",(project,)).fetchone()[0] >= MAX_THREADS:
                raise ChatError("project chat thread limit reached")
            rows = self._rows(thread_id)
            if len(rows) >= MAX_TURNS:
                raise ChatError("chat history full; use a new thread")
            if any(r["request_id"] == request_id for r in rows):
                raise ChatError("request already recorded; read history")
            prompt, used = _prompt(rows,text)
            pending = self.db.execute("SELECT startup_id FROM project_chat_inflight WHERE project=?",(project,)).fetchone()
            if pending and pending[0] == self.startup_id:
                raise ChatError("one chat request already in progress")
            # Stale startup reservations cannot authorize a result in a new startup.
            if pending:
                self.db.execute("DELETE FROM project_chat_inflight WHERE project=?",(project,))
            self.db.execute("INSERT INTO project_chat_inflight VALUES(?,?,?,?)",
                            (project,thread_id,request_id,self.startup_id))
            return role,identity,len(rows),prompt,used
        role,identity,count,prompt,used = self._tx(reserve)
        def release():
            self.db.execute("DELETE FROM project_chat_inflight WHERE project=? AND thread_id=? AND request_id=? AND startup_id=?",
                            (project,thread_id,request_id,self.startup_id))
        try:
            receipt = self.controller._provider.generate(dict(self.config),role,scope,prompt,max_tokens=MAX_TOKENS,require_json=False)
            if (type(receipt) is not dict or set(receipt)!=RECEIPT or receipt["provider"]!="local_qwen3"
                    or receipt["model"]!=self.config["model"] or receipt["role"]!=role or receipt["scope"]!=scope
                    or receipt["model_called"] is not True or receipt["quality_verified"] is not False
                    or receipt["tools"] is not False or receipt["dispatch"] is not False or receipt["decision"]!="not_reviewed"):
                raise ChatError("invalid local provider receipt")
            reply = _text(receipt["text"],MAX_REPLY)
            def finish():
                self._check(project,role_id,ready=True)
                pending = self.db.execute("SELECT thread_id,request_id,startup_id FROM project_chat_inflight WHERE project=?",(project,)).fetchone()
                if not pending or tuple(pending)!=(thread_id,request_id,self.startup_id):
                    raise ChatError("stale chat request")
                thread=self._thread(thread_id); rows=self._rows(thread_id)
                if len(rows)!=count or (thread and tuple(thread[k] for k in ("role_id","role","scope","workflow_version"))!=identity):
                    raise ChatError("chat history changed during generation")
                now=int(time.time())
                if thread is None:
                    if count!=0 or self.db.execute("SELECT COUNT(*) FROM project_chat_threads WHERE project=?",(project,)).fetchone()[0]>=MAX_THREADS:
                        raise ChatError("chat thread no longer eligible")
                    self.db.execute("INSERT INTO project_chat_threads VALUES(?,?,?,?,?,?,?)",
                                    (project,thread_id,*identity,now))
                self.db.execute("INSERT INTO project_chat_turns VALUES(?,?,?,?,?,?,?,?)",
                                (project,thread_id,count+1,request_id,text,reply,self.config["model"],now))
                release()
                return {"project":project,"thread_id":thread_id,"role_id":role_id,"role":role,
                        "scope":scope,"request_id":request_id,"turn_index":count+1,"reply":reply,
                        "model":self.config["model"],"workflow_version":self.version,"context_turns":used,
                        "proposal_only":True,"tools":False,"dispatch":False,"quality_verified":False}
            return self._tx(finish)
        except Exception:
            try:
                self._tx(release)
            except sqlite3.Error:
                pass
            raise ChatError("chat held or provider failed; no assistant message saved") from None
