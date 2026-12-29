import dataclasses,json,tempfile,unittest,http.client,io,contextlib
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
from unittest.mock import patch,MagicMock
spec=spec_from_file_location("core_transport",Path(__file__).resolve().parents[1]/"core_transport.py")
c=module_from_spec(spec);spec.loader.exec_module(c)

class FakeSocket:
    """Inert byte-stream socket with realistic recv splitting, no OS connection."""
    def __init__(self,raw,chunk_size=4096,hook=None):
        self.raw=raw;self.chunk_size=chunk_size;self.hook=hook
        self.sent=b"";self.address=None;self.closed=False;self.timeouts=[]
    def __enter__(self):return self
    def __exit__(self,*a):self.closed=True
    def settimeout(self,t):self.timeouts.append(t)
    def connect(self,address):self.address=address
    def sendall(self,b):self.sent=b
    def recv(self,n):
        if self.hook:self.hook()
        n=min(n,self.chunk_size)
        out,self.raw=self.raw[:n],self.raw[n:]
        return out

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.cfg=c.Session("http://127.0.0.1:48291","user1","conversation1","opaque-fixture","team1","slot1",True)
        self.body={"success":True,"meta":{"schema_version":1,"command":"team context"},"data":{"in_team":True,"conversation_id":"conversation1","team_id":"team1","slot_id":"slot1","role":"teammate","transport":"cli_assumed","allowed_tools":["team_members"],"agent_name":"PRIVATE-RESPONSE"}}
        self.tmp=tempfile.TemporaryDirectory()
        self.db=c.designer.q.open_db(Path(self.tmp.name)/"synthetic.sqlite",c.designer.PROJECT)
        c.designer.q.initialize(self.db,json.loads((Path(__file__).resolve().parents[2]/"synthetic-tasks.json").read_text()))
        self.t=c.designer.q.claim(self.db,"designer","fixture_designer")
        c.designer.q.register_handoff_artifact(self.db,self.t["id"],"artifact:wireframe")
    def tearDown(self):
        self.db.close();self.tmp.cleanup()
    def response(self,body=None,status="200 OK",ctype="application/json",length=None,extra=b"",**kwargs):
        body=json.dumps(self.body).encode() if body is None else body
        length=str(len(body)) if length is None else str(length)
        return FakeSocket(f"HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {length}\r\n".encode()+extra+b"\r\n"+body,**kwargs)
    def call(self,cfg=None):
        return c.prepare_handoff(self.db,self.t["id"],self.t["worker"],self.t["lease_token"],["artifact:wireframe"],cfg)
    def run_response(self,sock):
        with patch.object(c.socket,"socket",return_value=sock):return self.call(self.cfg)
    def test_exact_authenticated_read_only_get_and_debug(self):
        sock=self.response(chunk_size=17)
        out=io.StringIO()
        with patch.object(http.client.HTTPConnection,"debuglevel",1),contextlib.redirect_stdout(out),contextlib.redirect_stderr(out):
            result=self.run_response(sock)
        self.assertEqual(sock.address,("127.0.0.1",48291))
        self.assertEqual(sock.sent,b"GET /api/runtime/team-tools/context HTTP/1.1\r\nHost: 127.0.0.1:48291\r\nx-aionui-user-id: user1\r\nx-aionui-conversation-id: conversation1\r\nx-aionui-runtime-token: opaque-fixture\r\nAccept: application/json\r\nConnection: close\r\n\r\n")
        self.assertTrue(sock.closed);self.assertEqual(out.getvalue(),"")
        self.assertFalse(result["dispatch"]);self.assertFalse(result["context"]["agent_executed"])
        self.assertNotIn("opaque-fixture",repr(self.cfg));self.assertNotIn("opaque-fixture",repr(result))
        self.assertNotIn("PRIVATE-RESPONSE",repr(result))
    def test_disabled_invalid_endpoint_and_secret(self):
        with patch.object(c.socket,"socket") as ctor:
            for cfg in [None,dataclasses.replace(self.cfg,isolated_runtime_approved=False),*[dataclasses.replace(self.cfg,base_url=u) for u in ("https://127.0.0.1:9","http://localhost:9","http://127.0.0.1:9/path","http://127.0.0.1:9@evil.test","http://127.0.0.1:65536","http://127.0.0.1:1#foo")],dataclasses.replace(self.cfg,runtime_token="bad\r\nheader")]:
                with self.assertRaises(c.CoreError):self.call(cfg)
            ctor.assert_not_called()
    def test_invalid_response_denied(self):
        for sock in [self.response(status="302 Found"),self.response(status="401 Unauthorized"),self.response(ctype="text/html"),self.response(body=b"x"*(c.MAX_BODY+1)),self.response(body=b'{"success":false,"success":true}'),self.response(body=b"bad")]:
            with self.assertRaises(c.CoreError):self.run_response(sock)
            self.assertTrue(sock.closed)
    def test_exact_framing(self):
        body=json.dumps(self.body).encode()
        for sock in [
            self.response(length=len(body)+3),self.response(length=len(body)-1),
            self.response(extra=b"Content-Length: "+str(len(body)).encode()+b"\r\n"),
            self.response(extra=b"Transfer-Encoding: chunked\r\n"),
            self.response(extra=b"Transfer-Encoding: identity\r\n"),
            self.response(extra=b"Content-Encoding: gzip\r\n"),
            self.response(length="1, 1"),self.response(length="-1"),
            FakeSocket(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n"+body),
            FakeSocket(b"HTTP/1.1 200 OK\r\nPartial: headers"),
            self.response(body=body+b"x",length=len(body),chunk_size=1)
        ]:
            with self.assertRaises(c.CoreError):self.run_response(sock)
            self.assertTrue(sock.closed)
    def test_absolute_slow_headers_and_body_deadline(self):
        for chunk_size,delay in [(1,.20),(4096,1.6)]:
            tick=[0.]
            def drip():tick[0]+=delay
            sock=self.response(chunk_size=chunk_size,hook=drip)
            with patch.object(c.time,"monotonic",side_effect=lambda:tick[0]):
                with self.assertRaises(c.CoreError):self.run_response(sock)
            self.assertTrue(sock.closed)
            self.assertLessEqual(max(sock.timeouts),c.DEADLINE_SECONDS)
            self.assertGreaterEqual(tick[0],c.DEADLINE_SECONDS)
    def test_wrong_session_role_and_schema(self):
        for k,v in [("conversation_id","wrong"),("team_id","wrong"),("slot_id","wrong"),("role","lead"),("in_team",False),("allowed_tools",None),("transport","unknown")]:
            original=self.body["data"][k];self.body["data"][k]=v
            with self.assertRaises(c.CoreError):self.run_response(self.response())
            self.body["data"][k]=original
        self.body["meta"]["schema_version"]=True
        with self.assertRaises(c.CoreError):self.run_response(self.response())
    def test_queue_unchanged_and_role_revoked_during_get(self):
        before=c.designer.q.status(self.db);self.run_response(self.response())
        self.assertEqual(before,c.designer.q.status(self.db))
        done=[False]
        def revoke():
            if not done[0]:c.designer.q.set_role_enabled(self.db,"designer",False);done[0]=True
        with self.assertRaises(c.designer.AdapterError):self.run_response(self.response(hook=revoke))
    def test_local_unauthorized_prevents_network(self):
        c.designer.q.set_role_enabled(self.db,"designer",False)
        with patch.object(c.socket,"socket") as ctor:
            with self.assertRaises(c.designer.AdapterError):self.call(self.cfg)
            ctor.assert_not_called()
if __name__=="__main__":unittest.main()
