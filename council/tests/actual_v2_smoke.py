"""Opt-in, offline Qwen HTTP smoke on disposable synthetic state only.

Run with exact pinned runtime directory, model and archive paths. No production
configuration is read. No external provider, network download or tool execution.
"""
import argparse
import http.client
import json
from pathlib import Path
import secrets
import tempfile
import threading
from importlib.util import spec_from_file_location,module_from_spec

spec=spec_from_file_location("private_web",Path(__file__).resolve().parents[1]/"private_web.py")
w=module_from_spec(spec);spec.loader.exec_module(w)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--runtime-dir",required=True);ap.add_argument("--archive",required=True);ap.add_argument("--model",required=True)
    ap.add_argument("--followup",action="store_true",help="Also verify same-thread selected-agent continuity")
    args=ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="council-v2-actual-") as temp:
        root=Path(temp);state=root/"v2";state.mkdir(mode=0o700)
        token=secrets.token_urlsafe(32)
        ready=threading.Event();result={};project=w.launcher.native.SYNTHETIC_PROJECT
        def run():
            db=None
            try:
                db=w.launcher.q.open_db(":memory:",project)
                config={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":args.runtime_dir,
                        "archive_path":args.archive,"model_path":args.model}
                approval={"provider":"local_qwen3","model":config["model"],"scope":"bounded_read_only_native",
                          "reviewer":"synthetic_smoke","artifact_id":"artifact:synthetic-smoke"}
                c=w.launcher.LocalCouncil(db,"v2_actual_synthetic",config,approval)
                result["startup"]=c.status()["local_provider"]
                with w.PrivateWeb(0,{},"workspace",token,v2_state_dir=state,v2_builtin_controller=c) as server:
                    result["server"]=server;ready.set();server.serve_forever(poll_interval=.05)
            except Exception as exc:result["error"]=type(exc).__name__;ready.set()
            finally:
                if db:db.close()
        worker=threading.Thread(target=run);worker.start()
        if not ready.wait(150):raise RuntimeError("startup timeout")
        if "error" in result:raise RuntimeError(result["error"])
        server=result["server"]
        print(json.dumps({"startup":result["startup"]}),flush=True)
        def request(path,body=None,p=None,extra=None):
            conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=230)
            headers={"X-Council-Token":token}
            if p:headers["X-Council-Project"]=p
            if body is not None:
                headers["Origin"]=server.origin;headers["Content-Type"]="application/json";body=json.dumps(body)
            headers.update(extra or {})
            try:
                conn.request("GET" if body is None else "POST",path,body,headers)
                response=conn.getresponse();value=json.loads(response.read())
                if response.status!=200:raise RuntimeError(path+" returned "+str(response.status))
                return value
            finally:conn.close()
        try:
            assert result["startup"]["ready_for_bounded_review"] is True
            providers=request("/api/v2/providers")
            assert providers["profiles"][0]["id"]=="local-qwen" and providers["profiles"][0]["enabled"]
            request("/api/v2/providers/default",{"provider_id":"local-qwen","model":"qwen3-1.7b-q4km"})
            request("/api/v2/projects/save",{"id":"smoke","name":"Synthetic HTTP smoke"},p="smoke")
            def agent(id,parent,role,responsibility,model):
                return {"id":id,"name":id,"role":role,"responsibility":responsibility,"parent":parent,
                        "skills":[],"monitors":[],"model":model}
            company={"id":"smoke-co","name":"Synthetic smoke company","entry_agent":"lead",
                     "agents":[agent("lead",None,"Design advisor","Name one color in one short sentence.",None),
                               agent("child","lead","Review advisor","Name the color from the predecessor's answer in one short sentence.",
                                     {"provider_id":"local-qwen","model":"qwen3-1.7b-q4km"})],
                     "handoffs":[{"from":"lead","to":"child"}]}
            assert request("/api/v2/companies/save",company)["version"]==1
            request("/api/v2/companies/assign",{"company_id":"smoke-co","version":1},p="smoke")
            reply=request("/api/v2/company-chat/send",{"thread":"smoke","agent_id":None,"text":"For a fictional mock card, recommend blue and keep the answer short."},
                          p="smoke",extra={"X-Council-Scope":"synthetic"})
            print(json.dumps({"actual_http_reply":reply}),flush=True)
            history=request("/api/v2/company-chat",p="smoke",extra={"X-Council-Thread":"smoke"})
            assert history["history"]["turns"]==reply["turns"]
            assert [turn["agent_id"] for turn in reply["turns"]]==["lead","child"]
            assert all(turn["status"]=="completed" and turn["provider_id"]=="local-qwen" and
                       turn["model"]=="qwen3-1.7b-q4km" and turn["text"].strip() for turn in reply["turns"])
            print("PASS: actual offline Qwen lead and child HTTP inference; persisted synthetic receipt history",flush=True)
            if args.followup:
                follow=request("/api/v2/company-chat/send",{"thread":"smoke","agent_id":"child","text":"What exact color did I ask for in my previous message? Answer one short sentence."},
                               p="smoke",extra={"X-Council-Scope":"synthetic"})
                print(json.dumps({"actual_http_followup":follow}),flush=True)
                complete=request("/api/v2/company-chat",p="smoke",extra={"X-Council-Thread":"smoke"})
                assert complete["history"]["turns"]==reply["turns"]+follow["turns"]
                assert len(complete["history"].get("messages",[]))==2
                assert [turn["agent_id"] for turn in follow["turns"]]==["child"]
                assert follow["turns"][0]["status"]=="completed"
                assert "blue" in follow["turns"][0]["text"].casefold(), "actual followup did not recall requested color"
                print("PASS: same synthetic thread, actual selected child only, prior color recalled",flush=True)
        finally:server.shutdown();worker.join(10)
if __name__=="__main__":main()
