"""Single Council native specialist startup and assigned read-only review.

No server/process is launched at startup. The independently authorized injected
provider owns any actual local model execution and artifact verification.
"""
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec

def _load(name):
    spec=spec_from_file_location("native_stack_"+name,Path(__file__).with_name(name+".py"))
    module=module_from_spec(spec);spec.loader.exec_module(module);return module
lifecycle=_load("stack_lifecycle")
binding=_load("vedzora_binding")
ui=_load("ui_lead")
security=_load("security_reviewer")
q=lifecycle.q
SYNTHETIC_PROJECT="native-stack-synthetic"
ROLES=("designer","security_specialist")
MODELS=("qwen3-0.6b-q4km","qwen3-1.7b-q4km")
REF=re.compile(r"artifact:[A-Za-z0-9_-]{1,64}")

class NativeStackError(Exception):pass

def _stage(role,prompt):
    # Prefixes are fixed by the trusted internal orchestrator implementations;
    # no source/model output is inspected to classify stages.
    prefixes=(
        ("designer","UI lead planning.","lead_plan"),
        ("designer","Child UI review ","child_review"),
        ("designer","UI lead review.","lead_synthesis"),
        ("security_specialist","Security lead: plan bounded static defensive source review.","lead_plan"),
        ("security_specialist","Defensive static source review only.","child_review"),
        ("security_specialist","Security lead: review child observations.","lead_synthesis"),
    )
    for expected,prefix,stage in prefixes:
        if role==expected and type(prompt) is str and prompt.startswith(prefix):
            return stage
    raise NativeStackError("unknown trusted native stage")

def _validated_trace(role,proposal):
    """Only typed, validated logical child/lead outputs, never raw model text."""
    if role=="designer":
        return {"children":[{"id":x["id"],"focus":x["focus"],
                            "recommendation_ids":list(x["recommendation_ids"])}
                           for x in proposal["children"]],
                "priority_ids":list(proposal["priority_ids"])}
    return {"children":[{"id":x["objective_id"],"categories":list(x["categories"]),
                         "finding_ids":list(x["finding_ids"]),
                         "candidate_coverage_complete":x["candidate_coverage_complete"]}
                        for x in proposal["children"]],
            "lead_accepted":list(proposal["lead_accepted"]),
            "lead_needs_human_review":list(proposal["lead_needs_human_review"]),
            "candidate_coverage_complete":proposal["candidate_coverage_complete"]}

class NativeStack:
    """One startup and bounded review entrypoint, not a live upstream runtime."""
    def __init__(self,db,startup_id,config,provider,approval):
        if (type(config) is not dict or set(config)!={"enabled","tools","model","runtime_dir","archive_path","model_path"}
            or config["enabled"] is not True or config["tools"] is not False or config["model"] not in MODELS
            or not all(isinstance(config[k],str) and config[k].startswith("/") for k in ("runtime_dir","archive_path","model_path"))
            or not callable(provider)):
            raise NativeStackError("explicit approved local text-only provider config required")
        if (type(approval) is not dict or set(approval)!={"provider","model","scope","reviewer","artifact_id"}
            or approval["provider"]!="local_qwen3" or approval["model"]!=config["model"]
            or approval["scope"]!="bounded_read_only_native"
            or not isinstance(approval["reviewer"],str) or not q.WORKER_ID.fullmatch(approval["reviewer"])
            or not isinstance(approval["artifact_id"],str) or not REF.fullmatch(approval["artifact_id"])):
            raise NativeStackError("independent provider approval attestation required")
        self.db=db;self.startup_id=startup_id
        self._config=dict(config);self._provider=provider;self._approval=dict(approval)
        self.startup=lifecycle.start_stack(db,startup_id)

    def status(self):
        return {"lifecycle":lifecycle.status(self.db,self.startup_id),"native_modules_loaded":True,
                "provider_approval_attested":True,"provider_runtime_verified_at_startup":False,
                "original_aioncore_runtime":False,"original_decepticon_runtime":False,"automatic_dispatch":False}

    def _check(self,role,task_id,worker,lease,attempt,aid,visibility,source_path=None):
        q.begin(self.db)
        try:
            latest=self.db.execute("SELECT startup_id FROM stack_startups ORDER BY sequence DESC LIMIT 1").fetchone()
            if not latest or latest[0]!=self.startup_id or role not in ROLES or not q.role_enabled(self.db,role):
                raise NativeStackError("current startup and enabled specialist required")
            r=q.load(self.db,task_id)
            identity=self.db.execute("SELECT role FROM specialist_identity WHERE worker=?",(worker,)).fetchone()
            if (not identity or identity[0]!=role or worker==self._approval["reviewer"]
                or r["role"]!=role or r["scope"]!="read_only" or r["status"]!="claimed"
                or r["worker"]!=worker or type(attempt) is not int or r["attempts"]!=attempt
                or not isinstance(lease,str) or not secrets.compare_digest(lease,r["lease_token"] or "")
                or r["lease_until"]<=time.time() or json.loads(r["approval_required"])
                or not self.db.execute("SELECT 1 FROM handoff_artifacts WHERE task=? AND artifact_id=?",(task_id,aid)).fetchone()):
                raise NativeStackError("exact active read-only assigned task and registered artifact required")
            project=q.workspace_status(self.db)["project"]
            if visibility=="synthetic":
                if project!=SYNTHETIC_PROJECT or r["base_head"]!=q.HEAD or not task_id.startswith("COUNCIL-UX-" if role=="designer" else "COUNCIL-SEC-"):
                    raise NativeStackError("synthetic native project scope required")
            elif visibility=="approved_public":
                # Exact reserved, independently attested read-only task only.
                expected_task=binding.TASK if role=="designer" else binding.SEC_TASK
                if (project!=binding.PROJECT or task_id!=expected_task or not q.vedzora_task_bound(self.db,r,worker)
                    or (role=="security_specialist" and source_path!=binding.SEC_PATH)):
                    raise NativeStackError("approved public project-specific binding required")
            else:raise NativeStackError("public or synthetic source required")
            self.db.commit()
        except BaseException:
            self.db.rollback();raise

    def review_assigned(self,role,task_id,worker,lease,attempt,context,registry,*,observer=None):
        """Review one registered artifact; output only proposals, never submit or verify."""
        if role not in ROLES:raise NativeStackError("unknown specialist")
        if observer is not None and not callable(observer):raise NativeStackError("trusted trace observer required")
        # Validate and freeze context against exact digest before any provider call.
        module=ui if role=="designer" else security
        source_path=None
        # Real defensive review additionally requires controller-attested path/ref
        # metadata bound to this exact public source. No automatic source access.
        if role=="security_specialist" and type(context) is dict and type(registry) is dict:
            grant=registry.get(context.get("artifact_id")) if isinstance(context.get("artifact_id"),str) else None
            if type(grant) is dict and grant.get("visibility")=="approved_public":
                if (set(grant)!={"visibility","source_sha256","source_path","repository","ref","base"}
                    or grant["source_path"]!=binding.SEC_PATH or grant["repository"]!=binding.REPO
                    or grant["ref"]!=binding.REF or grant["base"]!=binding.BASE):
                    raise NativeStackError("exact approved public security source metadata required")
                source_path=grant["source_path"]
                registry={context["artifact_id"]:{"visibility":grant["visibility"],"source_sha256":grant["source_sha256"]}}
        aid,lines,digest=module._source(context,registry)
        context={"artifact_id":aid,"source":context["source"]}
        visibility=registry[aid]["visibility"]
        registry={aid:{"visibility":visibility,"source_sha256":digest}}
        module._source(context,registry)
        self._check(role,task_id,worker,lease,attempt,aid,visibility,source_path)
        receipts=[]
        last_stage=None
        provider_failed=False
        trace_project=q.workspace_status(self.db)["project"]
        def observe(event,stage,ordinal,**metadata):
            if observer is None:return
            # Trusted observer is for UI/recording only. Its failure cannot
            # change model decisions or existing claim/review semantics.
            try:
                observer({"event":event,"project":trace_project,"task":task_id,
                          "role":role,"stage":stage,"ordinal":ordinal,**metadata})
            except Exception:
                pass
        scope="public" if visibility=="approved_public" else "synthetic"
        def call(prompt,*,max_tokens=240,json_schema=None):
            nonlocal last_stage,provider_failed
            if len(receipts)>=4 or type(max_tokens) is not int or not 1<=max_tokens<=240:
                raise NativeStackError("bounded native review call limit")
            self._check(role,task_id,worker,lease,attempt,aid,visibility,source_path)
            # Exact Qwen provider contract; per-call verification is owned by provider.
            kwargs={"max_tokens":max_tokens,"require_json":True}
            if json_schema is not None:
                if role!="designer" or type(json_schema) is not dict:
                    raise NativeStackError("trusted Designer stage schema required")
                kwargs["json_schema"]=json_schema
            stage=_stage(role,prompt) if observer is not None else None
            ordinal=len(receipts)+1
            last_stage=stage
            invoked=False
            observe("provider_start",stage,ordinal,model_called_reported=False)
            try:
                # An observer may display a concurrent owner revocation.
                # Recheck before provider use; no new authority from observing.
                if observer is not None:
                    self._check(role,task_id,worker,lease,attempt,aid,visibility,source_path)
                invoked=True
                result=self._provider(dict(self._config),role,scope,prompt,**kwargs)
                if (type(result) is not dict or set(result)!={"provider","model","role","scope","text","model_called","quality_verified","tools","dispatch","decision"}
                    or result["provider"]!="local_qwen3" or result["model"]!=self._config["model"] or result["role"]!=role
                    or result["scope"]!=scope or type(result["text"]) is not str or result["model_called"] is not True
                    or result["quality_verified"] is not False or result["tools"] is not False or result["dispatch"] is not False
                    or result["decision"]!="not_reviewed"):
                    raise NativeStackError("unexpected provider receipt")
                self._check(role,task_id,worker,lease,attempt,aid,visibility,source_path)
            except Exception:
                provider_failed=True
                observe("provider_fail",stage,ordinal,provider_invoked=invoked,model_called_reported=False)
                raise
            receipts.append({"provider":"local_qwen3","model":result["model"],"model_called_reported":True})
            # Return is the checked provider receipt, not the stage validator.
            observe("provider_return",stage,ordinal,model_called_reported=True)
            return result["text"]
        try:
            proposal=(ui.orchestrate_ui(context,registry,call,schema_model_call=call) if role=="designer"
                      else security.orchestrate_security(context,registry,call))
        except Exception:
            if observer is not None and receipts and not provider_failed:
                observe("review_held",last_stage,len(receipts),model_called_reported=True)
            raise NativeStackError("native review failed or held; no proposal submitted") from None
        try:
            self._check(role,task_id,worker,lease,attempt,aid,visibility,source_path)
        except Exception:
            if observer is not None and receipts:
                observe("review_held",last_stage,len(receipts),model_called_reported=True)
            raise
        # These structured child/lead fields are emitted only after the
        # orchestrator's strict validators and the final assignment recheck.
        if observer is not None and receipts:
            observe("proposal_validated","lead_synthesis",len(receipts),
                    validated=_validated_trace(role,proposal),model_called_reported=True)
        return {"project":q.workspace_status(self.db)["project"],"task":task_id,"role":role,
                "artifact_id":aid,"source_sha256":digest,**({"source_path":source_path} if source_path is not None else {}),"proposal":proposal,"provider_receipts":receipts,
                "proposal_only":True,"independent_review_required":True,"automatic_submit":False,
                "original_upstream_runtime":False,"implementation_authorized":False,"dispatch":False}
