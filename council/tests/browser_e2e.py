"""Optional actual Playwright E2E; no real provider calls, only isolated fixture HTTP."""
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from test_private_web import w, TOKEN
from test_private_web_v2 import V2FakeProvider

def main():
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory);v2=root/"v2";v2.mkdir(mode=0o700)
        workspace=root/"workspace";workspace.mkdir(mode=0o700);(workspace/"fixture-repository").mkdir()
        ready=threading.Event();errors=[];state={}
        def serve():
            db=None
            try:
                project=w.launcher.native.SYNTHETIC_PROJECT
                db=w.launcher.q.open_db(root/"fixture.sqlite",project)
                w.launcher.q.initialize(db,[{"task_id":"COUNCIL-UX-001","title":"Fixture","owner_role":"designer","dependent_task_ids":[],"acceptance":["Fixture"],"allowed_mutation_scope":"read_only","permitted_path_scope":["example/ui.ts"],"approval_required":[]}])
                config={"enabled":True,"tools":False,"model":"qwen3-1.7b-q4km","runtime_dir":"/fake/runtime","archive_path":"/fake/archive","model_path":"/fake/model"}
                approval={"provider":"local_qwen3","model":config["model"],"scope":"bounded_read_only_native","reviewer":"fixture_qa","artifact_id":"artifact:approval-fixture"}
                provider=V2FakeProvider();controller=w.launcher.LocalCouncil(db,"v2_browser_fixture",config,approval,_provider=provider)
                with w.PrivateWeb(0,{project:controller},project,TOKEN,v2_state_dir=v2,v2_git_root=workspace) as server:
                    state["server"]=server;ready.set();server.serve_forever(poll_interval=.05)
            except BaseException as exc:
                errors.append(exc);ready.set()
            finally:
                if db:db.close()
        thread=threading.Thread(target=serve);thread.start()
        try:
            if not ready.wait(10):raise RuntimeError("fixture setup timeout")
            if errors:raise errors[0]
            env={**os.environ,"COUNCIL_E2E_URL":state["server"].origin,"COUNCIL_E2E_TOKEN":TOKEN}
            script=Path(__file__).with_name("private_web_browser_e2e.cjs")
            return subprocess.run(["node",str(script)],env=env,timeout=120,check=False).returncode
        finally:
            if "server" in state:state["server"].shutdown()
            thread.join(5)

if __name__=="__main__":raise SystemExit(main())
