"""Persistent project-scoped workflow DESIGN, independent of task runtime.

Creating agents, reporting lines, handoff edges or publishing this design never
changes queue roles, grants, lease state, permissions, provider calls or dispatch.
The existing owner-authenticated controller must mediate every mutation.
"""
import json
import re

ID = re.compile(r"[a-z][a-z0-9_]{1,39}")
PROJECT = re.compile(r"[a-zA-Z0-9_-]{1,64}")
MAX_AGENTS = 40
MAX_EDGES = 128
MAX_CONTEXT = 4000
MAX_NAME = 80
MAX_RESPONSIBILITY = 400
# Reserved identities and responsibilities are metadata only. Child slots
# model the existing bounded lead->child processes, not new worker authority.
BUILTINS = {
    "ceo": ("ceo", "CEO", None, "Own project direction and owner escalation."),
    "hr": ("hr", "HR", "ceo", "Coordinate workload and role allocation."),
    "cto": ("cto", "CTO", "ceo", "Review technical direction and design scope."),
    "developer": ("developer", "Developer", "cto", "Prepare scoped development proposals."),
    "tester": ("tester", "Tester", "cto", "Independently assess evidence and test proposals."),
    "senior_developer": ("senior_developer", "Senior Developer", "cto", "Provide senior technical review."),
    "junior_developer": ("junior_developer", "Junior Developer", "senior_developer", "Prepare bounded implementation candidates."),
    "designer": ("designer", "Aion Design Lead", "cto", "Plan bounded design child reviews and synthesize findings."),
    "security_specialist": ("security_specialist", "Decepticon Security Lead", "cto", "Plan bounded defensive source child reviews and synthesize findings."),
    "designer_child_1": ("designer_child", "Design Child 1", "designer", "Scoped read-only design assessment."),
    "designer_child_2": ("designer_child", "Design Child 2", "designer", "Scoped read-only design assessment."),
    "security_child_1": ("security_child", "Security Child 1", "security_specialist", "Scoped read-only defensive source assessment."),
    "security_child_2": ("security_child", "Security Child 2", "security_specialist", "Scoped read-only defensive source assessment."),
}
CHILDREN = {aid for aid,(role,_,_,_) in BUILTINS.items() if role in ("designer_child","security_child")}
class WorkflowError(Exception):
    pass

def default_config():
    return {"context":"","agents":[{"id":aid,"name":name,"role":role,"parent":parent,"responsibility":resp}
             for aid,(role,name,parent,resp) in BUILTINS.items()],
            "handoffs":[{"from":src,"to":dst} for src,dst in (
                 ("ceo","cto"),("cto","designer"),("cto","security_specialist"),
                 ("designer","tester"),("security_specialist","tester"),
                 ("developer","tester"),("senior_developer","junior_developer"))]}

def _text(value, limit, *, empty=False):
    if type(value) is not str:
        raise WorkflowError("bounded text required")
    try:
        encoded=value.encode("utf-8")
    except UnicodeError:
        raise WorkflowError("invalid text") from None
    if (len(encoded)>limit or (not empty and not value.strip()) or
        any((ord(ch)<32 and ch not in "\n\r\t") or ord(ch)==127 for ch in value)):
        raise WorkflowError("bounded text required")

def _dag(nodes, edges):
    """Kahn's algorithm, bounded by schema; edges are design, not routing."""
    indegree={key:0 for key in nodes}; children={key:[] for key in nodes}
    for source,destination in edges:
        children[source].append(destination); indegree[destination]+=1
    frontier=[key for key,value in indegree.items() if not value]
    seen=0
    while frontier:
        source=frontier.pop(); seen+=1
        for destination in children[source]:
            indegree[destination]-=1
            if not indegree[destination]:frontier.append(destination)
    if seen!=len(nodes):
        raise WorkflowError("workflow graph must be acyclic")

def validate_config(config):
    """Return a detached validated design, with no authorization effect."""
    if type(config) is not dict or set(config)!={"context","agents","handoffs"}:
        raise WorkflowError("exact workflow schema required")
    _text(config["context"],MAX_CONTEXT,empty=True)
    agents=config["agents"]; handoffs=config["handoffs"]
    if type(agents) is not list or not len(BUILTINS)<=len(agents)<=MAX_AGENTS:
        raise WorkflowError("bounded mandatory agent list required")
    if type(handoffs) is not list or len(handoffs)>MAX_EDGES:
        raise WorkflowError("bounded handoff list required")
    nodes={}
    for agent in agents:
        if type(agent) is not dict or set(agent)!={"id","name","role","parent","responsibility"}:
            raise WorkflowError("exact agent schema required")
        aid=agent["id"]
        if type(aid) is not str or not ID.fullmatch(aid) or aid in nodes:
            raise WorkflowError("unique bounded agent ID required")
        _text(agent["name"],MAX_NAME); _text(agent["responsibility"],MAX_RESPONSIBILITY)
        expected_role=BUILTINS[aid][0] if aid in BUILTINS else "advisory"
        if type(agent["role"]) is not str or agent["role"]!=expected_role:
            raise WorkflowError("fixed built-in roles; custom agents advisory only")
        parent=agent["parent"]
        if aid=="ceo":
            if parent is not None:raise WorkflowError("CEO is the sole root")
        elif type(parent) is not str or not ID.fullmatch(parent) or parent==aid:
            raise WorkflowError("valid non-self parent required")
        if aid in CHILDREN and parent!=BUILTINS[aid][2]:
            raise WorkflowError("fixed specialist lead-child relationship")
        nodes[aid]=agent
    if not set(BUILTINS)<=set(nodes):
        raise WorkflowError("built-in agents are mandatory")
    hierarchy=[]
    for aid,agent in nodes.items():
        parent=agent["parent"]
        if parent is not None:
            if parent not in nodes or parent in CHILDREN:
                raise WorkflowError("invalid reporting line")
            hierarchy.append((parent,aid))
    _dag(nodes,hierarchy)
    edges=[]; seen=set()
    for edge in handoffs:
        if type(edge) is not dict or set(edge)!={"from","to"}:
            raise WorkflowError("exact handoff schema required")
        source,destination=edge["from"],edge["to"]
        if (type(source) is not str or type(destination) is not str or
            source not in nodes or destination not in nodes or source==destination or
            (source,destination) in seen):
            raise WorkflowError("valid unique non-self handoff required")
        seen.add((source,destination));edges.append((source,destination))
    _dag(nodes,edges)
    return json.loads(json.dumps(config,ensure_ascii=False,separators=(",",":")))

def _project(db):
    # Existing queue controller owns the immutable DB/project binding.
    row=db.execute("SELECT project FROM workspace WHERE singleton=1").fetchone()
    if not row or type(row[0]) is not str or not PROJECT.fullmatch(row[0]):
        raise WorkflowError("bound project DB required")
    return row[0]

def _encode(config):
    return json.dumps(config,ensure_ascii=False,sort_keys=True,separators=(",",":"))

def _ensure(db,project):
    db.execute("""CREATE TABLE IF NOT EXISTS workflow_drafts(
        project TEXT PRIMARY KEY, revision INTEGER NOT NULL CHECK(revision>=0), config TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS workflow_versions(
        project TEXT NOT NULL, version INTEGER NOT NULL CHECK(version>=1),
        revision INTEGER NOT NULL CHECK(revision>=0), config TEXT NOT NULL,
        PRIMARY KEY(project,version), UNIQUE(project,revision))""")
    db.execute("INSERT OR IGNORE INTO workflow_drafts VALUES(?,0,?)",
               (project,_encode(validate_config(default_config()))))

def _state(db,project):
    draft=db.execute("SELECT revision,config FROM workflow_drafts WHERE project=?",(project,)).fetchone()
    active=db.execute("SELECT version,revision,config FROM workflow_versions WHERE project=? ORDER BY version DESC LIMIT 1",(project,)).fetchone()
    return {"project":project,
            "draft":{"revision":draft[0],"config":validate_config(json.loads(draft[1]))},
            "active":None if active is None else {"version":active[0],"revision":active[1],
                      "config":validate_config(json.loads(active[2]))}}

def _revision(expected):
    if type(expected) is not int or not 0<=expected<2**62:
        raise WorkflowError("valid expected revision required")

def _transaction(db, action):
    db.execute("BEGIN IMMEDIATE")
    try:
        project=_project(db);_ensure(db,project)
        result=action(project)
        db.commit()
        return result
    except BaseException:
        db.rollback()
        raise

def get_workflow(db):
    """Return the current per-project draft and active immutable version."""
    return _transaction(db,lambda project:_state(db,project))

def save_draft(db, config, expected_revision):
    """Save a detached validated draft with optimistic revision checking."""
    _revision(expected_revision)
    serialized=_encode(validate_config(config))
    def update(project):
        row=db.execute("SELECT revision FROM workflow_drafts WHERE project=?",(project,)).fetchone()
        if row[0]!=expected_revision:
            raise WorkflowError("draft revision conflict")
        db.execute("UPDATE workflow_drafts SET revision=revision+1,config=? WHERE project=?",
                   (serialized,project))
        return _state(db,project)
    return _transaction(db,update)

def publish(db, expected_revision):
    """Version immutable design only. Repeated publish of same draft is idempotent."""
    _revision(expected_revision)
    def activate(project):
        row=db.execute("SELECT revision,config FROM workflow_drafts WHERE project=?",(project,)).fetchone()
        if row[0]!=expected_revision:
            raise WorkflowError("draft revision conflict")
        payload=_encode(validate_config(json.loads(row[1])))
        current=db.execute("SELECT MAX(version) FROM workflow_versions WHERE project=?",(project,)).fetchone()[0]
        prior=db.execute("SELECT version FROM workflow_versions WHERE project=? AND revision=?",(project,expected_revision)).fetchone()
        if prior is None:
            db.execute("INSERT INTO workflow_versions VALUES(?,?,?,?)",
                       (project,(current or 0)+1,expected_revision,payload))
        return _state(db,project)
    return _transaction(db,activate)

def get_version(db, version):
    """Retrieve a historical immutable design for this project only."""
    if type(version) is not int or not 1<=version<2**62:
        raise WorkflowError("valid version required")
    def read(project):
        row=db.execute("SELECT version,revision,config FROM workflow_versions WHERE project=? AND version=?",
                       (project,version)).fetchone()
        if row is None:raise WorkflowError("unknown workflow version")
        return {"version":row[0],"revision":row[1],"config":validate_config(json.loads(row[2]))}
    return _transaction(db,read)

def _active_only(db):
    """Read published snapshot without initializing or modifying any table."""
    project=_project(db)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_versions'").fetchone():
        return project,None
    row=db.execute("SELECT version,revision,config FROM workflow_versions WHERE project=? ORDER BY version DESC LIMIT 1",
                   (project,)).fetchone()
    return project,None if row is None else {"version":row[0],"revision":row[1],
        "config":validate_config(json.loads(row[2]))}

def resolve_agent(db, agent_id):
    """Resolve logical identity against ACTIVE design only; not worker authority."""
    if type(agent_id) is not str or not ID.fullmatch(agent_id):
        raise WorkflowError("valid agent identity required")
    project,active=_active_only(db)
    if active is None:
        raise WorkflowError("publish a workflow before resolving logical agents")
    agent=next((a for a in active["config"]["agents"] if a["id"]==agent_id),None)
    if agent is None:raise WorkflowError("unknown active logical agent")
    return {"project":project,"version":active["version"],"revision":active["revision"],
            "agent":agent,"runtime_authority":False}

def route_allowed(db, from_id, to_id):
    """Check ACTIVE directed handoff visibility; never dispatch or approve."""
    if (type(from_id) is not str or type(to_id) is not str or
        not ID.fullmatch(from_id) or not ID.fullmatch(to_id) or from_id==to_id):
        return False
    _,active=_active_only(db)
    if active is None:return False
    return any(edge["from"]==from_id and edge["to"]==to_id
               for edge in active["config"]["handoffs"])
