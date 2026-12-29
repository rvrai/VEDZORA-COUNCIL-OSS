"""Local-only synthetic Council board. No external runtime, network target, or private DB."""
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import json, secrets, tempfile, os, re
# The sibling coordinator is loaded by exact path, not arbitrary import or provider.
from importlib.util import spec_from_file_location, module_from_spec
spec=spec_from_file_location("council_board_queue", Path(__file__).with_name("queue.py"))
q=module_from_spec(spec);spec.loader.exec_module(q)
ROOT=Path(__file__).resolve().parent
PROJECT="synthetic-board"
ASSETS={"/":("board.html","text/html; charset=utf-8"),"/board.js":("board.js","text/javascript; charset=utf-8"),"/board.css":("board.css","text/css; charset=utf-8")}

def seed(db):
    q.initialize(db,json.loads((ROOT.parent/"synthetic-tasks.json").read_text()))
    t=q.claim(db,"designer","demo_designer")
    q.register_handoff_artifact(db,t["id"],"artifact:fictional-wireframe")
    q.handoff(db,t["id"],"demo_designer",t["lease_token"],"junior_developer",
              {"summary":"Fictional layout review","artifact_ids":["artifact:fictional-wireframe"],"next_action":"Independent implementation review"})
    q.submit(db,t["id"],"demo_designer",t["lease_token"],{"summary":"Synthetic handoff only","artifact_ids":["artifact:fictional-wireframe"],"checks":[{"check":"Example fixture","result":"pass"}],"base_head":q.HEAD,"candidate_head":q.HEAD})

def safe_state(db):
    w=q.workspace_status(db)
    tasks=[{"id":r["id"],"role":r["role"],"status":r["status"],"approval_held":bool(r["approval_required"])} for r in q.status(db)]
    handoffs=[]
    for e in q.history(db):
        if e["action"]!="handoff":continue
        d=e["details"]
        refs=[a for a in d.get("record",{}).get("artifact_ids",[]) if isinstance(a,str) and re.fullmatch(r"artifact:[a-zA-Z0-9_-]{1,64}",a)]
        handoffs.append({"task":e["task"],"from_role":d["from_role"],"to_role":d["to_role"],"artifact_ids":refs,"dispatch":False})
    return {"project":w["project"],"roles":w["roles"],"adapters":{k:{"name":v["name"],"runtime":False,"availability":v["availability"]} for k,v in w["adapters"].items()},"tasks":tasks,"handoffs":handoffs,"mode":"synthetic only"}

def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError("Duplicate key")
        result[key]=value
    return result

class Board(HTTPServer):
    def __init__(self,port,db_path,token):
        self.db_path=Path(db_path);self.token=token
        super().__init__(("127.0.0.1",port),Handler)
        self.origin=f"http://127.0.0.1:{self.server_port}"
        self.host=f"127.0.0.1:{self.server_port}"

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(3)
    def log_message(self,*args):pass
    def reply(self,status,body=b"",content="application/json; charset=utf-8"):
        self.send_response(status);self.send_header("Content-Type",content)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header("X-Frame-Options","DENY")
        self.end_headers();self.wfile.write(body)
    def json_reply(self,status,value):self.reply(status,json.dumps(value).encode())
    def boundary(self,post=False):
        hosts=self.headers.get_all("Host",[]);origins=self.headers.get_all("Origin",[])
        return (hosts==[self.server.host] and (origins==[self.server.origin] if post else origins in ([],[self.server.origin])))
    def authenticated(self):
        values=self.headers.get_all("X-Council-Token",[])
        return len(values)==1 and secrets.compare_digest(values[0].encode(),self.server.token.encode())
    def do_GET(self):
        if not self.boundary():return self.json_reply(403,{"error":"Forbidden"})
        if self.path in ASSETS:
            name,content=ASSETS[self.path]
            return self.reply(200,(ROOT/name).read_bytes(),content)
        if self.path!="/api/state":return self.json_reply(404,{"error":"Not found"})
        if not self.authenticated():return self.json_reply(403,{"error":"Forbidden"})
        db=q.open_db(self.server.db_path,PROJECT)
        try:self.json_reply(200,safe_state(db))
        finally:db.close()
    def do_POST(self):
        if not self.boundary(post=True) or not self.authenticated():return self.json_reply(403,{"error":"Forbidden"})
        if self.path!="/api/toggle":return self.json_reply(404,{"error":"Not found"})
        if self.headers.get_all("Transfer-Encoding",[]):return self.json_reply(400,{"error":"Unsupported encoding"})
        if self.headers.get_all("Content-Type",[])!=["application/json"]:return self.json_reply(415,{"error":"JSON required"})
        lengths=self.headers.get_all("Content-Length",[])
        if len(lengths)!=1 or not lengths[0].isdigit() or not 0<int(lengths[0])<=512:return self.json_reply(400,{"error":"Invalid length"})
        try:body=json.loads(self.rfile.read(int(lengths[0])),object_pairs_hook=unique_object)
        except (ValueError,UnicodeError):return self.json_reply(400,{"error":"Invalid JSON"})
        if not isinstance(body,dict) or set(body)!={"project","role","enabled"} or body["project"]!=PROJECT or body["role"] not in ("designer","security_specialist") or type(body["enabled"]) is not bool:return self.json_reply(400,{"error":"Invalid request"})
        db=q.open_db(self.server.db_path,PROJECT)
        try:q.set_role_enabled(db,body["role"],body["enabled"]);self.json_reply(200,safe_state(db))
        finally:db.close()

def main():
    with tempfile.TemporaryDirectory(prefix="council-synthetic-board-") as folder:
        path=Path(folder);path.chmod(0o700)
        token=secrets.token_urlsafe(32)
        fd=os.open(path/"access-token",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f:f.write(token)
        db=q.open_db(path/"synthetic.sqlite",PROJECT);seed(db);db.close()
        with Board(0,path/"synthetic.sqlite",token) as server:
            print("Local-only board: "+server.origin)
            print("Read the token from the private access-token file: "+str(path/"access-token"))
            print("Synthetic data only. Stop with Ctrl+C; demo database/token removed.")
            try:server.serve_forever()
            except KeyboardInterrupt:pass
if __name__=="__main__":main()
