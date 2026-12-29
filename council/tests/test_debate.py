import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
from importlib.util import spec_from_file_location,module_from_spec
sp=spec_from_file_location("debate",Path(__file__).resolve().parents[1]/"debate.py");d=module_from_spec(sp);sp.loader.exec_module(d)
class DebateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.db=d.q.open_db(Path(self.temp.name)/"demo.sqlite",d.PROJECT)
        d.q.initialize(self.db,json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text()))
        self.task=d.q.claim(self.db,"designer","fixture_designer");self.id=self.task["id"]
        for a in ["artifact:a","artifact:b"]:d.q.register_handoff_artifact(self.db,self.id,a)
        self.participants=[{"worker":"fixture_designer","role":"designer"},{"worker":"fixture_tester","role":"tester"}]
    def tearDown(self):self.db.close();self.temp.cleanup()
    def open(self,topic="design"):return d.open_disagreement(self.db,self.id,topic,self.participants)
    def pos(self,tokens,who,stance,ref="artifact:a",topic="design"):return d.record_position(self.db,self.id,who,tokens[who],topic,stance,[ref])
    def test_two_rounds_unresolved_escalate_distinct_cto(self):
        t=self.open();before=d.q.status(self.db)
        self.pos(t,"fixture_designer","support");self.pos(t,"fixture_tester","oppose")
        self.assertEqual(d.advance(self.db,self.id),{"status":"open","round":2})
        with self.assertRaises(d.DebateError):self.pos(t,"fixture_designer","support")
        self.pos(t,"fixture_designer","support","artifact:b");self.pos(t,"fixture_tester","needs_evidence")
        self.assertEqual(d.advance(self.db,self.id),{"status":"escalated","target_role":"distinct_cto"});self.assertEqual(before,d.q.status(self.db))
    def test_agreement_is_advisory_only(self):
        t=self.open();before=d.q.status(self.db);self.pos(t,"fixture_designer","support");self.pos(t,"fixture_tester","support")
        self.assertEqual(d.advance(self.db,self.id),{"status":"agreement_recorded","approval":False});self.assertEqual(before,d.q.status(self.db))
        with self.assertRaises(d.DebateError):self.open()
    def test_policy_security_always_owner(self):
        t=self.open("security")
        for w in t:self.pos(t,w,"support",topic="security")
        self.assertEqual(d.advance(self.db,self.id),{"status":"escalated","target_role":"owner"})
    def test_deadline_and_no_role_self_amplification(self):
        with self.assertRaises(d.DebateError):d.open_disagreement(self.db,self.id,"design",[self.participants[0],{"worker":"alias","role":"designer"}])
        t=self.open()
        with patch.object(d.time,"time",return_value=d.status(self.db,self.id)["deadline"]+1):
            self.assertEqual(d.advance(self.db,self.id)["status"],"escalated")
    def test_offtopic_token_cross_task_and_duplicate_denied(self):
        t=self.open()
        with self.assertRaises(d.DebateError):self.pos(t,"fixture_designer","support",topic="security")
        with self.assertRaises(d.DebateError):d.record_position(self.db,self.id,"fixture_designer",t["fixture_tester"],"design","support",["artifact:a"])
        with self.assertRaises(d.DebateError):self.pos(t,"fixture_designer","support","artifact:unregistered")
        self.pos(t,"fixture_designer","support")
        with self.assertRaises(d.DebateError):self.pos(t,"fixture_designer","oppose","artifact:b")
        with self.assertRaises(d.DebateError):d.advance(self.db,self.id)
        self.assertNotIn(t["fixture_designer"],json.dumps(d.q.history(self.db)))
    def test_expired_lease_open_rejected(self):
        self.db.execute("UPDATE tasks SET lease_until=? WHERE id=?",(d.time.time()-1,self.id))
        with self.assertRaises(d.DebateError):self.open()
    def test_reassigned_or_expired_binding_escalates_owner(self):
        t=self.open()
        self.db.execute("UPDATE tasks SET lease_until=? WHERE id=?",(d.time.time()-1,self.id))
        new=d.q.claim(self.db,"designer","fixture_new")
        self.assertEqual(new["id"],self.id)
        before=d.q.status(self.db)
        self.assertEqual(self.pos(t,"fixture_designer","support"),{"status":"escalated","target_role":"owner"})
        self.assertEqual(before,d.q.status(self.db))
        self.assertFalse(any(x["action"]=="disagreement_position" for x in d.q.history(self.db,self.id)))
    def test_verified_submitted_task_binding_cannot_advance(self):
        t=self.task
        d.q.submit(self.db,t["id"],t["worker"],t["lease_token"],{"summary":"fictional","artifact_ids":["artifact:a"],"checks":[{"check":"fixture","result":"pass"}],"base_head":d.q.HEAD,"candidate_head":d.q.HEAD})
        tokens=self.open();d.q.review(self.db,self.id,"fixture_qa","tester","pass","synthetic")
        before=d.q.status(self.db)
        self.assertEqual(d.advance(self.db,self.id),{"status":"escalated","target_role":"owner"})
        self.assertEqual(before,d.q.status(self.db))
    def test_security_task_cannot_be_mislabeled_design(self):
        t=d.q.claim(self.db,"security_specialist","fixture_security")
        sid=t["id"];d.q.register_handoff_artifact(self.db,sid,"artifact:sec")
        participants=[{"worker":"fixture_security","role":"security_specialist"},{"worker":"fixture_tester","role":"tester"}]
        with self.assertRaises(d.DebateError):d.open_disagreement(self.db,sid,"design",participants)
        tokens=d.open_disagreement(self.db,sid,"security",participants)
        for who,token in tokens.items():d.record_position(self.db,sid,who,token,"security","support",["artifact:sec"])
        self.assertEqual(d.advance(self.db,sid),{"status":"escalated","target_role":"owner"})
    def test_disabled_after_votes_escalates_no_agreement(self):
        t=self.open();self.pos(t,"fixture_designer","support");self.pos(t,"fixture_tester","support")
        before=d.q.status(self.db);d.q.set_role_enabled(self.db,"designer",False)
        self.assertEqual(d.advance(self.db,self.id),{"status":"escalated","target_role":"owner"})
        self.assertEqual(before,d.q.status(self.db))
        self.assertFalse(any(x["action"]=="disagreement_agreement" for x in d.q.history(self.db,self.id)))
    def test_distinct_cto_participant_routes_owner(self):
        self.participants[1]={"worker":"fixture_cto","role":"cto"};t=self.open()
        with patch.object(d.time,"time",return_value=d.status(self.db,self.id)["deadline"]+1):self.assertEqual(d.advance(self.db,self.id)["target_role"],"owner")
if __name__=="__main__":unittest.main()
