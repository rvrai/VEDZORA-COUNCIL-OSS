import copy,sqlite3,tempfile,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
def load(name):
    spec=spec_from_file_location(name,Path(__file__).resolve().parents[1]/(name+".py"))
    m=module_from_spec(spec);spec.loader.exec_module(m);return m
w=load("workflow"); q=load("queue")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"project.sqlite"
        self.db=q.open_db(self.path,"test_project")
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def draft(self):return w.get_workflow(self.db)["draft"]["config"]
    def agent(self,conf,aid):return next(a for a in conf["agents"] if a["id"]==aid)
    def test_defaults_and_no_queue_mutations(self):
        before=q.workspace_status(self.db)
        state=w.get_workflow(self.db)
        self.assertEqual(state["project"],"test_project");self.assertIsNone(state["active"])
        self.assertEqual(state["draft"]["revision"],0)
        self.assertEqual(set(a["id"] for a in state["draft"]["config"]["agents"]),set(w.BUILTINS))
        self.assertEqual(q.workspace_status(self.db),before)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0],0)
    def test_create_agent_save_publish_edit_immutable(self):
        conf=self.draft();conf["context"]="Public website review"
        conf["agents"].append(dict(id="researcher",name="Researcher",role="advisory",parent="cto",responsibility="Compare public UX ideas"))
        conf["handoffs"].append({"from":"researcher","to":"tester"})
        state=w.save_draft(self.db,conf,0)
        self.assertEqual(state["draft"]["revision"],1);self.assertIsNone(state["active"])
        pub=w.publish(self.db,1);self.assertEqual(pub["active"]["version"],1)
        self.assertEqual(w.publish(self.db,1),pub)
        conf["context"]="New draft"
        saved=w.save_draft(self.db,conf,1)
        self.assertEqual(saved["draft"]["revision"],2)
        self.assertEqual(saved["active"]["config"]["context"],"Public website review")
        second=w.publish(self.db,2)
        self.assertEqual(second["active"]["version"],2)
        self.assertEqual(w.get_version(self.db,1)["config"]["context"],"Public website review")
        self.assertEqual(w.get_version(self.db,2)["config"]["context"],"New draft")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM workflow_versions").fetchone()[0],2)
    def test_conflict_and_detached_values(self):
        conf=self.draft();w.save_draft(self.db,conf,0)
        conf["context"]="not persisted"
        self.assertEqual(self.draft()["context"],"")
        with self.assertRaisesRegex(w.WorkflowError,"revision conflict"):w.save_draft(self.db,conf,0)
        with self.assertRaisesRegex(w.WorkflowError,"revision conflict"):w.publish(self.db,0)
        for rev in (True,-1,"1"):
            with self.assertRaises(w.WorkflowError):w.publish(self.db,rev)
    def test_hierarchy_rejections(self):
        for edit in (
            lambda c:self.agent(c,"ceo").update(parent="cto"),
            lambda c:self.agent(c,"cto").update(parent="developer"),
            lambda c:self.agent(c,"hr").update(parent="missing"),
            lambda c:self.agent(c,"hr").update(parent="hr"),
            lambda c:self.agent(c,"designer_child_1").update(parent="cto"),
            lambda c:self.agent(c,"hr").update(parent="security_child_1"),
            lambda c:self.agent(c,"hr").update(role="ceo"),
            lambda c:c["agents"].pop(0),
            lambda c:c["agents"].append(copy.deepcopy(c["agents"][0])),
            lambda c:c["agents"].append(dict(id="custom",name="Custom",role="developer",parent="ceo",responsibility="x"))):
            conf=self.draft();edit(conf)
            with self.assertRaises(w.WorkflowError):w.save_draft(self.db,conf,0)
        self.assertEqual(w.get_workflow(self.db)["draft"]["revision"],0)
    def test_handoff_graph_rejections(self):
        for edge in ({"from":"tester","to":"ceo"},{"from":"ceo","to":"ceo"},{"from":"ceo","to":"missing"},
                     {"from":"ceo","to":"cto"},{"from":"ceo","to":"hr","grant":"admin"}):
            conf=self.draft();conf["handoffs"].append(edge)
            with self.assertRaises(w.WorkflowError):w.save_draft(self.db,conf,0)
    def test_text_and_schema_bounds(self):
        for edit in (lambda c:c.update(context="x"*4001),lambda c:c.update(context="\x00"),
            lambda c:c.update(runtime=True),lambda c:self.agent(c,"hr").update(name=""),
            lambda c:self.agent(c,"hr").update(responsibility="x"*401),
            lambda c:self.agent(c,"hr").update(permission="admin"),
            lambda c:c["agents"].append(dict(id="../bad",name="Bad",role="advisory",parent="ceo",responsibility="x"))):
            conf=self.draft();edit(conf)
            with self.assertRaises(w.WorkflowError):w.save_draft(self.db,conf,0)
    def test_distinct_projects_and_reopen(self):
        conf=self.draft();conf["context"]="Project A private design"
        w.save_draft(self.db,conf,0);w.publish(self.db,1)
        other=q.open_db(Path(self.tmp.name)/"other.sqlite","other_project")
        try:
            state=w.get_workflow(other)
            self.assertEqual(state["draft"]["config"]["context"],"");self.assertIsNone(state["active"])
            with self.assertRaises(w.WorkflowError):w.get_version(other,1)
        finally:other.close()
        self.db.close()
        with self.assertRaises(q.QueueError):q.open_db(self.path,"other_project")
        self.db=q.open_db(self.path,"test_project")
        self.assertEqual(w.get_workflow(self.db)["active"]["config"]["context"],"Project A private design")
    def test_no_workspace_denied(self):
        db=sqlite3.connect(":memory:",isolation_level=None)
        try:
            db.execute("CREATE TABLE workspace(singleton INTEGER,project TEXT)")
            with self.assertRaises(w.WorkflowError):w.get_workflow(db)
        finally:db.close()


    def test_active_route_and_agent_resolution_never_uses_draft(self):
        self.assertFalse(w.route_allowed(self.db,"ceo","cto"))
        with self.assertRaises(w.WorkflowError):w.resolve_agent(self.db,"ceo")
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='workflow_versions'").fetchone())
        conf=self.draft()
        conf["agents"].append(dict(id="researcher",name="Researcher",role="advisory",parent="cto",responsibility="Public research"))
        conf["handoffs"].append({"from":"researcher","to":"tester"})
        w.save_draft(self.db,conf,0)
        self.assertFalse(w.route_allowed(self.db,"researcher","tester"))
        with self.assertRaises(w.WorkflowError):w.resolve_agent(self.db,"researcher")
        w.publish(self.db,1)
        self.assertTrue(w.route_allowed(self.db,"researcher","tester"))
        self.assertFalse(w.route_allowed(self.db,"tester","researcher"))
        self.assertFalse(w.route_allowed(self.db,"researcher","missing"))
        result=w.resolve_agent(self.db,"researcher")
        self.assertEqual(result["version"],1);self.assertEqual(result["agent"]["role"],"advisory")
        self.assertIs(result["runtime_authority"],False)
        conf["handoffs"].pop()
        w.save_draft(self.db,conf,1)
        self.assertTrue(w.route_allowed(self.db,"researcher","tester"))
        w.publish(self.db,2)
        self.assertFalse(w.route_allowed(self.db,"researcher","tester"))
        self.assertEqual(w.resolve_agent(self.db,"researcher")["version"],2)
if __name__=="__main__":unittest.main()
