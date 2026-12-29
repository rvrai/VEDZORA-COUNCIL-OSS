import http.client,json,tempfile,threading,unittest
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
spec=spec_from_file_location("board",Path(__file__).resolve().parents[1]/"board.py")
b=module_from_spec(spec);spec.loader.exec_module(b)
class BoardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/"demo.sqlite";db=b.q.open_db(self.path,b.PROJECT);b.seed(db);db.close()
        self.server=b.Board(0,self.path,"fixture-token-not-real");self.t=threading.Thread(target=self.server.serve_forever,daemon=True);self.t.start()
    def tearDown(self):self.server.shutdown();self.server.server_close();self.t.join();self.temp.cleanup()
    def request(self,path="/api/state",method="GET",auth=True,origin=None,host=None,body=None):
        h={"Host":host or self.server.host}
        if auth:h["X-Council-Token"]="fixture-token-not-real"
        if origin is not None:h["Origin"]=origin
        if body is not None:h["Content-Type"]="application/json";body=json.dumps(body)
        c=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=2)
        try:c.request(method,path,body=body,headers=h);r=c.getresponse();data=r.read();return r.status,r.getheaders(),data
        finally:c.close()
    def toggle(self,**overrides):
        data={"project":b.PROJECT,"role":"designer","enabled":False};data.update(overrides)
        return self.request("/api/toggle","POST",origin=self.server.origin,body=data)
    def test_loopback_auth_and_headers(self):
        self.assertEqual(self.server.server_address[0],"127.0.0.1")
        self.assertEqual(self.request(auth=False)[0],403)
        status,headers,data=self.request()
        self.assertEqual(status,200);self.assertEqual(dict(headers)["Cache-Control"],"no-store");self.assertIn("frame-ancestors 'none'",dict(headers)["Content-Security-Policy"])
        self.assertNotIn(b"fixture-token",data);self.assertNotIn(b"lease_token",data)
    def test_cross_origin_host_and_paths_denied(self):
        self.assertEqual(self.request(origin="https://example.test")[0],403)
        self.assertEqual(self.request(host="evil.example")[0],403)
        self.assertEqual(self.request("/api/state?project=other")[0],404)
        self.assertEqual(self.request("/../queue.py")[0],404)
        self.assertEqual(self.request("/api/toggle","POST",origin="https://example.test",body={"project":b.PROJECT,"role":"designer","enabled":False})[0],403)
        self.assertEqual(self.request("/api/toggle","POST",body={})[0],403)
    def test_actual_persisted_toggle_and_holds(self):
        before=json.loads(self.request()[2]);self.assertTrue(before["roles"]["designer"])
        self.assertEqual(self.toggle()[0],200)
        after=json.loads(self.request()[2]);self.assertFalse(after["roles"]["designer"]);self.assertTrue(after["roles"]["security_specialist"])
        self.assertEqual(before["tasks"],after["tasks"])
        db=b.q.open_db(self.path,b.PROJECT)
        try:self.assertFalse(b.q.role_enabled(db,"designer"));self.assertTrue(any(e["action"]=="role_toggle" for e in b.q.history(db)))
        finally:db.close()
        self.assertEqual(self.toggle(enabled=True)[0],200)
        self.assertTrue(json.loads(self.request()[2])["roles"]["designer"])
    def test_schema_rejects_cross_project_escalation_and_missing_auth(self):
        self.assertEqual(self.toggle(project="other")[0],400)
        for role in ("cto","senior_developer","tester","junior_developer"):self.assertEqual(self.toggle(role=role)[0],400)
        self.assertEqual(self.toggle(enabled="false")[0],400)
        self.assertEqual(self.toggle(command="ignored")[0],400)
        self.assertEqual(self.request("/api/toggle","POST",auth=False,origin=self.server.origin,body={})[0],403)
        self.assertTrue(json.loads(self.request()[2])["roles"]["designer"])
    def test_duplicate_json_keys_and_transfer_encoding_denied(self):
        raw='{"project":"other","project":"synthetic-board","role":"designer","enabled":false}'
        for extra in ({},{"Transfer-Encoding":"chunked"}):
            c=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=2)
            try:
                c.request("POST","/api/toggle",body=raw,headers={"Host":self.server.host,"Origin":self.server.origin,"X-Council-Token":"fixture-token-not-real","Content-Type":"application/json",**extra})
                response=c.getresponse();self.assertEqual(response.status,400);response.read()
            finally:c.close()
        self.assertTrue(json.loads(self.request()[2])["roles"]["designer"])
    def test_handoff_read_only_and_runtime_disabled(self):
        state=json.loads(self.request()[2]);self.assertEqual(state["handoffs"][0]["artifact_ids"],["artifact:fictional-wireframe"])
        self.assertFalse(state["handoffs"][0]["dispatch"]);self.assertNotIn("record",state["handoffs"][0]);self.assertTrue(all(not x["runtime"] for x in state["adapters"].values()))
        self.assertEqual(self.request("/api/handoff","POST",origin=self.server.origin,body={})[0],404)
    def test_escaping_and_public_shell_no_data(self):
        _,_,html=self.request("/",auth=False);self.assertNotIn(b"Synthetic example COUNCIL",html)
        _,_,js=self.request("/board.js",auth=False);self.assertIn(b"textContent",js);self.assertNotIn(b"innerHTML",js);self.assertNotIn(b"localStorage",js);self.assertNotIn(b"eval(",js)
if __name__=="__main__":unittest.main()
