"use strict";
const $=id=>document.getElementById(id);
let token="",project="",busy=false,workflowState=null,chatState=null;
function text(node,value){node.textContent=String(value);}
function message(value){text($("message"),value);}
async function api(path,body,additionalHeaders={}){
 const headers={"X-Council-Token":token,...additionalHeaders};if(project&&!headers["X-Council-Project"])headers["X-Council-Project"]=project;
 const opts={headers,credentials:"omit",cache:"no-store",redirect:"error"};
 if(body!==undefined){opts.method="POST";headers["Content-Type"]="application/json";opts.body=JSON.stringify(body);}
 const r=await fetch(path,opts);if(!r.ok){const error=Error("Request rejected or held.");error.status=r.status;throw error;}return r.json();
}
function make(tag,value){const e=document.createElement(tag);if(value!==undefined)text(e,value);return e;}
function render(s){
 text($("provider-status"),s.local_provider.probe_state+" · artifact integrity "+(s.local_provider.artifact_integrity_verified?"verified":"unverified")+" · bounded review "+(s.local_provider.ready_for_bounded_review?"ready":"held"));
 const roles=$("roles");roles.replaceChildren();
 for(const [role,v] of Object.entries(s.specialists)){
  const card=make("div");card.className="role-card";const detail=make("div"),name=make("strong",role==="designer"?"Designer":"Security Reviewer");
  detail.append(name,make("p",v.engine),make("p",(v.desired_enabled?"Enabled":"Disabled")+" · upstream runtime "+(v.runtime_ready?"ready":"unverified")));
  const b=make("button",v.desired_enabled?"Turn off":"Turn on");b.disabled=busy;b.addEventListener("click",()=>run(async()=>{await api("/api/toggle",{role,enabled:!v.desired_enabled});await refresh();await loadChatStatus();}));
  card.append(detail,b);roles.append(card);
 }
 const tasks=$("tasks");tasks.replaceChildren();
 for(const t of s.tasks){
  const tr=make("tr");for(const v of [t.id,t.role,t.status,t.attempts,t.approval_held?"Held":"None recorded"])tr.append(make("td",v));tasks.append(tr);
 }
 if(!s.tasks.length){const row=make("tr"),td=make("td","No recorded tasks.");td.colSpan=5;row.append(td);tasks.append(row);}
 const available=s.prepared_review_available===true;
 text($("review-hint"),available?"An owner-prepared exact assignment is available. Run only on explicit request.":"No prepared request. Use the private CLI for manual assigned review.");
 $("review").disabled=busy||!available||!s.local_provider.ready_for_bounded_review;
 text($("proposal"),s.last_proposal?JSON.stringify(s.last_proposal,null,2):"No proposal returned in this session.");
 const feed=$("activity");feed.replaceChildren();for(const e of s.activity||[]){
  const row=make("div");row.className="activity-item";const at=make("time",new Date(e.at*1000).toLocaleTimeString());
  let label=e.action.replaceAll("_"," ")+" · "+e.task;
  if(e.from_role&&e.to_role)label+=" · "+e.from_role+" → "+e.to_role;else if(e.role)label+=" · "+e.role;
  if(e.stage)label+=" · "+e.stage.replaceAll("_"," ")+" #"+e.ordinal;
  if(e.state)label+=" · "+e.state;if(e.enabled!==undefined)label+=" · "+(e.enabled?"enabled":"disabled");
  if(e.version!==undefined)label+=" · version "+e.version;if(e.model_calls!==undefined)label+=" · "+e.model_calls+" model calls";
  row.append(at,make("span",label));feed.append(row);
 }
 if(!feed.childNodes.length)feed.append(make("p","No recorded activity."));
}
async function refresh(){const s=await api("/api/state");render(s);}
function draftConfig(){const value=JSON.parse($("workflow-json").value);if(!value||typeof value!=="object"||!Array.isArray(value.agents)||!Array.isArray(value.handoffs))throw Error("Draft shape");return value;}
function options(select,agents){select.replaceChildren();for(const a of agents){const o=make("option",a.name+" ("+a.id+")");o.value=a.id;select.append(o);}}
function renderDraft(config){
 const agents=$("agents");agents.replaceChildren();for(const a of config.agents){
  const tile=make("div");tile.className="agent-tile";tile.append(make("strong",a.name),make("p",a.id+" · "+a.role),make("p","Reports to: "+(a.parent||"root")),make("p",a.responsibility));
  const edit=make("button","Edit");edit.className="secondary";edit.addEventListener("click",()=>{$("agent-id").value=a.id;$("agent-name").value=a.name;$("agent-responsibility").value=a.responsibility;$("agent-parent").value=a.parent||"";});tile.append(edit);agents.append(tile);}
 for(const id of ["agent-parent","handoff-from","handoff-to"])options($(id),config.agents);
 const links=$("handoffs");links.replaceChildren();for(const edge of config.handoffs){
  const li=make("li",edge.from+" → "+edge.to),remove=make("button","Remove");remove.className="secondary link-remove";remove.addEventListener("click",()=>editDraft(c=>{c.handoffs=c.handoffs.filter(e=>!(e.from===edge.from&&e.to===edge.to));}));li.append(remove);links.append(li);}

}
function renderWorkflow(state){
 workflowState=state;const d=state.draft; text($("workflow-version"),"Draft revision "+d.revision+" · Active "+(state.active?"version "+state.active.version+" (revision "+state.active.revision+")":"none"));
 $("workflow-json").value=JSON.stringify(d.config,null,2);renderDraft(d.config);$("publish-workflow").disabled=false;
}
async function loadWorkflow(){renderWorkflow(await api("/api/workflow"));}
async function loadChatStatus(){
 const data=await api("/api/chat/status");chatState=data.available?data.status:null;
 $("chat-agent").replaceChildren();$("send-chat").disabled=true;
 if(!chatState){text($("chat-hint"),data.reason||"No approved project chat configured; unavailable.");$("chat-history").replaceChildren(make("p","No chat available."));return;}
 for(const [id,role] of Object.entries(chatState.roles)){const o=make("option",id+" · "+role.role+(role.enabled?"":" (off)"));o.value=id;o.disabled=!role.enabled;$("chat-agent").append(o);}
 text($("chat-hint"),chatState.ready?"Local public/synthetic chat ready. Replies are proposals, never actions.":"Local chat held; no model calls.");
 $("send-chat").disabled=!chatState.ready||!$("chat-agent").value;
 await loadChatHistory();
}
async function loadChatHistory(){
 if(!chatState)return;
 const thread=$("chat-thread").value.trim();if(!thread)throw Error("thread required");
 const data=await api("/api/chat/history",undefined,{"X-Council-Thread":thread});
 const history=$("chat-history");history.replaceChildren();
 for(const turn of data.turns||[]){
  const user=make("div");user.className="chat-item";user.append(make("strong","Owner · turn "+turn.turn_index),make("p",turn.user_text));
  const agent=make("div");agent.className="chat-item";agent.append(make("strong",data.role_id+" · "+data.scope),make("p",turn.assistant_text));history.append(user,agent);
 }
 if(!history.childNodes.length)history.append(make("p","No completed chat turns in this thread."));
 if(data.role_id)$("chat-agent").value=data.role_id;if(data.scope)$("chat-scope").value=data.scope;
}
$("load-chat").addEventListener("click",()=>run(loadChatHistory));
$("send-chat").addEventListener("click",()=>run(async()=>{
 if(!chatState||!chatState.ready||!$("chat-attest").checked)throw Error("explicit scope required");
 const textValue=$("chat-text").value.trim();if(!textValue)throw Error("message required");
 const request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
 await api("/api/chat/send",{thread_id:$("chat-thread").value.trim(),role_id:$("chat-agent").value,scope:$("chat-scope").value,request_id,text:textValue,attestation:true});
 $("chat-text").value="";$("chat-attest").checked=false;await loadChatHistory();
}));
async function loadProject(){
 const legacy=isLegacyProject();
 $("legacy-workspace").hidden=!legacy;
 if(legacy){await refresh();await loadWorkflow();$("chat-history").replaceChildren();$("chat-text").value="";$("chat-attest").checked=false;await loadChatStatus();}
 await loadV2Project();
}
function editDraft(fn){try{const config=draftConfig();fn(config);$("workflow-json").value=JSON.stringify(config,null,2);renderDraft(config);message("Draft edited locally; save to persist.");}catch(e){message("Invalid draft; correct JSON or reload.");}}
$("preview-workflow").addEventListener("click",()=>editDraft(()=>{}));
$("add-agent").addEventListener("click",()=>editDraft(c=>{
 const id=$("agent-id").value.trim(),name=$("agent-name").value.trim(),parent=$("agent-parent").value,responsibility=$("agent-responsibility").value.trim();
 if(!id||!name||!parent||!responsibility)throw Error("required fields");
 c.agents.push({id,name,role:"advisory",parent,responsibility});
}));
$("update-agent").addEventListener("click",()=>editDraft(c=>{
 const id=$("agent-id").value.trim(),a=c.agents.find(x=>x.id===id),name=$("agent-name").value.trim(),responsibility=$("agent-responsibility").value.trim();
 if(!a||!name||!responsibility)throw Error("select existing agent");
 a.name=name;a.responsibility=responsibility;
 if(a.role==="advisory"){const parent=$("agent-parent").value;if(!parent||parent===id)throw Error("invalid parent");a.parent=parent;}
}));
$("add-handoff").addEventListener("click",()=>editDraft(c=>{const from=$("handoff-from").value,to=$("handoff-to").value;if(!from||!to||from===to)throw Error("invalid edge");c.handoffs.push({from,to});}));
$("save-workflow").addEventListener("click",()=>run(async()=>{if(!workflowState)throw Error("no state");renderWorkflow(await api("/api/workflow/draft",{config:draftConfig(),expected_revision:workflowState.draft.revision}));}));
$("publish-workflow").addEventListener("click",()=>run(async()=>{if(!workflowState)throw Error("no state");if(JSON.stringify(draftConfig())!==JSON.stringify(workflowState.draft.config))throw Error("save draft first");renderWorkflow(await api("/api/workflow/publish",{expected_revision:workflowState.draft.revision}));await loadChatStatus();}));
async function run(fn){if(busy)return;busy=true;$("project").disabled=true;$("lock").disabled=true;message("Request running; recorded activity updates after completion.");try{await fn();message("");}catch(e){message("Request rejected or held. Check the selected profile, scope or required fields.");}finally{busy=false;$("project").disabled=false;$("lock").disabled=false;try{if(token&&project&&isLegacyProject())await refresh();}catch(e){message("State unavailable; retry.");}}}
$("unlock").addEventListener("click",()=>run(async()=>{
 token=$("token").value;$("token").value="";project="";
 try{await loadProjects();await loadProject();$("login").hidden=true;$("workspace").hidden=false;setView("company");}
 catch(e){token="";project="";resetV2();throw e;}
}));
$("project").addEventListener("change",()=>run(async()=>{project=$("project").value;$("company-thread").value="company-chat";await loadProject();}));
$("refresh").addEventListener("click",()=>run(loadProject));
$("review").addEventListener("click",()=>run(async()=>{await api("/api/review",{action:"run_prepared_review"});await refresh();}));
$("lock").addEventListener("click",()=>{token="";project="";$("workspace").hidden=true;$("login").hidden=false;$("proposal").textContent="No proposal returned in this session."; $("roles").replaceChildren();$("tasks").replaceChildren();$("agents").replaceChildren();$("handoffs").replaceChildren();$("workflow-json").value="";$("chat-history").replaceChildren();$("chat-text").value="";workflowState=null;chatState=null;$("activity").replaceChildren();resetV2();message("Locked.");});

setInterval(()=>{if(token&&project&&!busy&&isLegacyProject())refresh().catch(()=>message("State unavailable; retry."));},5000);

// Council v2 — owner-local configuration and actual advisory receipts.
let v2Available=true,v2Projects=[],providerState={profiles:[],default:null},companyState={companies:[],assigned:null};
let companyDraft={id:"",name:"",entry_agent:"",agents:[],handoffs:[]},savedVersion=null,editingAgent=null,agentSkills=[],agentMonitors=[],catalogs=new Map(),view="company";
const PRESETS={
 "CEO":"Set strategic goals and review advisory proposals.",
 "CTO":"Review architecture, technical plans, implementation risks and tradeoffs.",
 "CFO":"Review fictional budget assumptions and cost tradeoffs; no transactions.",
 "Product Manager":"Clarify requirements, acceptance criteria and roadmap priorities.",
 "Developer":"Propose implementation changes and explain likely tradeoffs.",
 "Web Developer":"Review web architecture, responsiveness, and implementation.",
 "Android Developer":"Review Android architecture and implementation considerations.",
 "Designer":"Review visual hierarchy, accessibility, and interface consistency.",
 "Tester":"Review acceptance criteria, test scenarios and regressions.",
 "Security Reviewer":"Review authorized defensive security evidence and recommend mitigations.",
 "Researcher":"Summarize approved public or synthetic research evidence.",
 "Operations":"Review operational readiness, runbooks and reliability risks.",
 "HR":"Review fictional workforce planning and collaboration responsibilities.",
 "Custom":""
};
const SKILLS=["Architecture","Software development","Web development","Android / Kotlin","UI / UX design","Accessibility","Testing","Security review","Documentation","Product management","Cost estimation","Research","Reliability"];
const MONITORS=["Build health","Test failures","Accessibility","Design consistency","Security findings","Dependencies","Performance","Task status","Delivery readiness","Budget assumptions","Documentation"];
function selectValues(el,items,selected){
 el.replaceChildren();for(const item of items){const v=typeof item==="string"?{id:item,label:item}:item;const o=make("option",v.label);o.value=v.id;if(v.disabled)o.disabled=true;el.append(o);}
 if(selected!==undefined&&Array.from(el.options).some(o=>o.value===selected))el.value=selected;
}
function projectName(id){return v2Projects.find(p=>p.id===id)?.name||id;}
function isLegacyProject(){return v2Projects.some(p=>p.id===project&&p.legacy);}
async function loadProjects(preferred){
 let data;try{data=await api("/api/v2/projects");v2Available=true;}catch(error){if(error.status!==404)throw error;const old=await api("/api/projects");v2Available=false;data={projects:old.projects.map(id=>({id,name:id,legacy:true})),default_project:old.default_project};}
 v2Projects=data.projects;selectValues($("project"),v2Projects.map(p=>({id:p.id,label:p.name})),preferred||data.default_project);
 project=$("project").value;if(!project)throw Error("No projects");
}
function setView(name){
 view=!v2Available?"legacy":name==="legacy"&&!isLegacyProject()?"company":name;
 for(const panel of ["settings","company","conversation"])$("v2-"+panel).hidden=view!==panel;
 $("legacy-workspace").hidden=view!=="legacy"||!isLegacyProject();
 for(const button of $("workspace-nav").querySelectorAll("button")){button.setAttribute("aria-current",button.dataset.view===view?"page":"false");button.disabled=button.dataset.view==="legacy"?!isLegacyProject():!v2Available;}
}
$("workspace-nav").addEventListener("click",event=>{const b=event.target.closest("button[data-view]");if(b&&!busy)setView(b.dataset.view);});
$("palette").addEventListener("change",()=>{document.documentElement.dataset.palette=$("palette").value;});
$("create-project").addEventListener("click",()=>run(async()=>{
 const id=$("new-project-id").value.trim(),name=$("new-project-name").value.trim();if(!id||!name)throw Error("project fields required");
 await api("/api/v2/projects/save",{id,name},{"X-Council-Project":id});
 $("new-project-id").value="";$("new-project-name").value="";await loadProjects(id);await loadProject();setView("company");
}));
function resetProvider(){
 for(const id of ["provider-id","provider-label","provider-url","provider-key"])$(id).value="";
 $("provider-id").readOnly=false;$("provider-enabled").checked=false;$("provider-clear-key").checked=false;$("provider-kind").value="ollama";providerKind();
}
function providerKind(){const local=["ollama","local-openai"].includes($("provider-kind").value);$("provider-url-wrap").hidden=!local;$("provider-url").required=local;if(!local)$("provider-url").value="";$("provider-key").value="";}
$("provider-kind").addEventListener("change",providerKind);
$("reset-provider").addEventListener("click",resetProvider);
function providerChoices(includeDefault=false){
 const items=providerState.profiles.map(p=>({id:p.id,label:p.label+" · "+p.kind+(p.enabled?"":" (disabled)")}));
 return includeDefault?[{id:"",label:"Inherit global default"},...items]:items;
}
function modelChoices(el,provider,selected){
 const list=catalogs.get(provider)||[];const values=selected&&!list.includes(selected)?[{id:selected,label:selected+" (saved; rediscover to check)"},...list]:list;
 selectValues(el,values,selected);
}
function renderProviders(){
 const cards=$("v2-providers");cards.replaceChildren();
 for(const p of providerState.profiles){
  const card=make("div");card.className="role-card";const detail=make("div");detail.append(make("strong",p.label),make("p",p.kind+" · "+(p.enabled?"Enabled":"Disabled")),make("p",p.has_key?"Key saved (hidden)":"No key saved"));if(p.base_url)detail.append(make("p",p.base_url));card.append(detail);
  if(p.kind!=="builtin"){const b=make("button","Edit profile");b.className="secondary";b.addEventListener("click",()=>{resetProvider();$("provider-id").value=p.id;$("provider-id").readOnly=true;$("provider-label").value=p.label;$("provider-kind").value=p.kind;providerKind();if(["ollama","local-openai"].includes(p.kind))$("provider-url").value=p.base_url;$("provider-enabled").checked=p.enabled;});card.append(b);}cards.append(card);
 }
 const d=providerState.default;
 text($("v2-default-status"),d?"Global default: "+d.provider_id+" / "+d.model:"No default configured.");
 const current=$("default-provider").value||d?.provider_id;
 selectValues($("default-provider"),providerChoices(),current);
 modelChoices($("default-model"),$("default-provider").value,d?.provider_id===$("default-provider").value?d.model:undefined);
 const agentP=$("company-model-provider").value,agentM=$("company-model").value;
 selectValues($("company-model-provider"),providerChoices(true),agentP);
 modelChoices($("company-model"),$("company-model-provider").value,agentM);
}
async function loadProviders(){providerState=await api("/api/v2/providers");renderProviders();}
$("provider-form").addEventListener("submit",e=>{e.preventDefault();const key=$("provider-key").value;const clear=$("provider-clear-key").checked;$("provider-key").value="";if(busy)return;
 run(async()=>{
  const kind=$("provider-kind").value,body={id:$("provider-id").value.trim(),label:$("provider-label").value.trim(),kind,enabled:$("provider-enabled").checked};
  if(["ollama","local-openai"].includes(kind))body.base_url=$("provider-url").value.trim();if(clear&&key)throw Error("choose either replace or clear");if(clear||key)body.api_key=clear?"":key;
  try{await api("/api/v2/providers/save",body);}finally{delete body.api_key;}
  catalogs.delete(body.id);resetProvider();await loadProviders();
 });
});
async function discover(provider,modelEl){
 if(!provider)throw Error("select provider");const result=await api("/api/v2/providers/models",{provider_id:provider});const models=Array.isArray(result)?result:result.models;
 if(!Array.isArray(models))throw Error("catalog unavailable");catalogs.set(provider,models);modelChoices(modelEl,provider);text($("discovery-status"),models.length+" model(s) discovered for "+provider+".");
}
$("default-provider").addEventListener("change",()=>modelChoices($("default-model"),$("default-provider").value,providerState.default?.provider_id===$("default-provider").value?providerState.default.model:undefined));
$("discover-models").addEventListener("click",()=>run(()=>discover($("default-provider").value,$("default-model"))));
$("set-default-model").addEventListener("click",()=>run(async()=>{const provider_id=$("default-provider").value,model=$("default-model").value;if(!provider_id||!model)throw Error("select discovered model");await api("/api/v2/providers/default",{provider_id,model});await loadProviders();}));
$("company-model-provider").addEventListener("change",()=>modelChoices($("company-model"),$("company-model-provider").value));
$("discover-agent-models").addEventListener("click",()=>run(()=>discover($("company-model-provider").value,$("company-model"))));
function initPresets(){
 selectValues($("company-role-preset"),Object.keys(PRESETS),"CTO");
 selectValues($("company-responsibility-preset"),Object.keys(PRESETS),"CTO");
 selectValues($("skill-preset"),SKILLS);selectValues($("monitor-preset"),MONITORS);
}
function applyPreset(role){if(role!=="Custom"){$("company-agent-role").value=role;$("company-responsibility").value=PRESETS[role];$("company-responsibility-preset").value=role;}}
$("company-role-preset").addEventListener("change",()=>applyPreset($("company-role-preset").value));
$("company-responsibility-preset").addEventListener("change",()=>{const role=$("company-responsibility-preset").value;if(role!=="Custom")$("company-responsibility").value=PRESETS[role];});
function renderTags(){
 for(const [type,tags] of [["skill",agentSkills],["monitor",agentMonitors]]){
  const root=$(type+"-tags");root.replaceChildren();
  for(const tag of tags){const pill=make("span",tag);pill.className="tag";const remove=make("button","×");remove.type="button";remove.setAttribute("aria-label","Remove "+type+" "+tag);remove.className="secondary";remove.addEventListener("click",()=>{tags.splice(tags.indexOf(tag),1);renderTags();});pill.append(remove);root.append(pill);}
 }
}
function addTag(type,source){
 const tags=type==="skill"?agentSkills:agentMonitors;const val=$(type+"-"+source).value.trim();
 if(val&&!tags.includes(val)&&tags.length<12){tags.push(val);renderTags();if(source==="custom")$(type+"-"+source).value="";}else message("Use a unique tag; up to 12 tags per category.");
}
for(const type of ["skill","monitor"]){$("add-"+type+"-preset").addEventListener("click",()=>addTag(type,"preset"));$("add-custom-"+type).addEventListener("click",()=>addTag(type,"custom"));}
function resetAgent(){
 editingAgent=null;$("company-agent-id").readOnly=false;$("company-agent-id").value="";$("company-agent-name").value="";$("company-role-preset").value="CTO";applyPreset("CTO");
 $("company-parent").value=companyDraft.agents[0]?.id||"";$("company-model-provider").value="";modelChoices($("company-model"),"");
 agentSkills=[];agentMonitors=[];$("skill-custom").value="";$("monitor-custom").value="";renderTags();text($("save-company-agent"),"Add agent to draft");
}
$("reset-company-agent").addEventListener("click",resetAgent);
function companyPayload(){return {...companyDraft,id:$("company-id").value.trim(),name:$("company-name").value.trim(),entry_agent:$("company-entry").value};}
function dirtyCompany(){savedVersion=null;$("assign-company").disabled=true;}
function renderCompany(){
 const agents=$("company-agents");agents.replaceChildren();
 const choices=companyDraft.agents.map(a=>({id:a.id,label:a.name+" ("+a.id+")"}));
 const entry=companyDraft.entry_agent||choices[0]?.id;
 selectValues($("company-entry"),choices,entry);companyDraft.entry_agent=$("company-entry").value;
 for(const id of ["company-from","company-to"])selectValues($(id),choices,$(id).value);
 selectValues($("company-parent"),[{id:"",label:"No parent (root)"},...choices.filter(a=>a.id!==editingAgent)],$("company-parent").value);
 for(const a of companyDraft.agents){
  const card=make("div");card.className="agent-tile";card.append(make("strong",a.name),make("p",a.role+" · "+a.id),make("p",a.responsibility),make("p","Reports to: "+(a.parent||"root")),make("p","Skills: "+(a.skills.join(", ")||"None")),make("p","Monitoring: "+(a.monitors.join(", ")||"None")),make("p",a.model?"Model: "+a.model.provider_id+" / "+a.model.model:"Model: global default"));
  const actions=make("div");actions.className="card-actions";const edit=make("button","Edit "+a.name);edit.className="secondary";edit.addEventListener("click",()=>editCompanyAgent(a));const remove=make("button","Remove "+a.name);remove.className="secondary";remove.addEventListener("click",()=>{if(companyDraft.agents.some(x=>x.parent===a.id)){message("Reassign reporting agents before removing their parent.");return;}companyDraft.agents=companyDraft.agents.filter(x=>x.id!==a.id);companyDraft.handoffs=companyDraft.handoffs.filter(e=>e.from!==a.id&&e.to!==a.id);if(companyDraft.entry_agent===a.id)companyDraft.entry_agent="";dirtyCompany();renderCompany();resetAgent();});actions.append(edit,remove);card.append(actions);agents.append(card);
 }
 if(!agents.childNodes.length)agents.append(make("p","Add a lead agent, then reporting agents and directed handoffs."));
 const links=$("company-handoffs");links.replaceChildren();for(const edge of companyDraft.handoffs){const li=make("li",edge.from+" → "+edge.to);const b=make("button","Remove");b.className="secondary link-remove";b.setAttribute("aria-label","Remove handoff "+edge.from+" to "+edge.to);b.addEventListener("click",()=>{companyDraft.handoffs=companyDraft.handoffs.filter(e=>e!==edge);dirtyCompany();renderCompany();});li.append(b);links.append(li);}
 $("assign-company").disabled=!savedVersion;
}
function editCompanyAgent(a){
 editingAgent=a.id;$("company-agent-id").value=a.id;$("company-agent-id").readOnly=true;$("company-agent-name").value=a.name;$("company-agent-role").value=a.role;$("company-responsibility").value=a.responsibility;
 $("company-role-preset").value=Object.hasOwn(PRESETS,a.role)?a.role:"Custom";$("company-responsibility-preset").value="Custom";
 renderCompany();$("company-parent").value=a.parent||"";agentSkills=[...a.skills];agentMonitors=[...a.monitors];renderTags();
 $("company-model-provider").value=a.model?.provider_id||"";modelChoices($("company-model"),a.model?.provider_id||"",a.model?.model);text($("save-company-agent"),"Update agent in draft");
}
function loadCompanyDraft(company=null){
 companyDraft=company?{id:company.id,name:company.name,entry_agent:company.entry_agent,agents:structuredClone(company.agents),handoffs:structuredClone(company.handoffs)}:{id:"",name:"",entry_agent:"",agents:[],handoffs:[]};
 savedVersion=company?{id:company.id,version:company.version}:null;$("company-id").value=companyDraft.id;$("company-name").value=companyDraft.name;renderCompany();resetAgent();
}
$("company-agent-form").addEventListener("submit",event=>{event.preventDefault();if(busy)return;
 const id=$("company-agent-id").value.trim(),name=$("company-agent-name").value.trim(),role=$("company-agent-role").value.trim(),responsibility=$("company-responsibility").value.trim(),provider_id=$("company-model-provider").value,model=$("company-model").value,parent=$("company-parent").value||null;
 if(!id||!name||!role||!responsibility||(provider_id&&!model)||(id===parent)||(!editingAgent&&companyDraft.agents.some(a=>a.id===id))){message("Check unique agent ID, responsibility, parent and model.");return;}
 if(companyDraft.agents.length>=16&&!editingAgent){message("Up to 16 agents per company.");return;}
 const a={id,name,role,responsibility,skills:[...agentSkills],monitors:[...agentMonitors],parent,model:provider_id?{provider_id,model}:null};
 if(editingAgent)companyDraft.agents=companyDraft.agents.map(x=>x.id===editingAgent?a:x);else companyDraft.agents.push(a);
 dirtyCompany();renderCompany();resetAgent();
});
for(const id of ["company-id","company-name","company-entry"])$(id).addEventListener("input",()=>{companyDraft.entry_agent=$("company-entry").value;dirtyCompany();});
$("add-company-handoff").addEventListener("click",()=>{const from=$("company-from").value,to=$("company-to").value;if(!from||!to||from===to||companyDraft.handoffs.some(e=>e.from===from&&e.to===to)){message("Choose two different agents and a unique route.");return;}companyDraft.handoffs.push({from,to});dirtyCompany();renderCompany();});
$("new-company").addEventListener("click",()=>loadCompanyDraft());
$("load-company").addEventListener("click",()=>{const company=companyState.companies.find(x=>x.id===$("saved-company").value);if(company)loadCompanyDraft(company);});
async function loadCompanies(){
 companyState=await api("/api/v2/companies");const selected=$("saved-company").value;
 selectValues($("saved-company"),companyState.companies.map(c=>({id:c.id,label:c.name+" · v"+c.version})),selected);
 const a=companyState.assigned;text($("company-assignment"),a?projectName(project)+" uses "+a.name+" · version "+a.version:"No company assigned to "+projectName(project)+".");
}
$("save-company").addEventListener("click",()=>run(async()=>{const result=await api("/api/v2/companies/save",companyPayload());await loadCompanies();loadCompanyDraft(result);$("saved-company").value=result.id;}));
$("assign-company").addEventListener("click",()=>run(async()=>{if(!savedVersion)throw Error("save first");await api("/api/v2/companies/assign",{company_id:savedVersion.id,version:savedVersion.version});await loadCompanies();await loadCompanyChat();}));
function renderReceipts(history){
 const target=$("company-chat-history");target.replaceChildren();const turns=history?.turns||[];
 function receipt(item){const row=make("div");row.className="chat-item agent-receipt";const status=make("span",item.status);status.className="receipt-status";status.dataset.status=item.status;
  const meta=make("p");meta.className="receipt-meta";meta.append(document.createTextNode(item.provider_id+" / "+item.model+" · "),status);row.append(make("strong",item.agent_name+" ("+item.agent_id+")"),meta,make("p",item.text));target.append(row);}
 let cursor=0;
 for(const task of history?.messages||[]){
  if(!Number.isInteger(task.turn_start)||!Number.isInteger(task.turn_end)||task.turn_start<cursor||task.turn_end<task.turn_start||task.turn_end>turns.length)continue;
  while(cursor<task.turn_start)receipt(turns[cursor++]);
  const row=make("div");row.className="chat-item owner-message";row.append(make("strong","Owner · "+(task.agent_id||"Company entry")),make("p",task.text));target.append(row);
  while(cursor<task.turn_end)receipt(turns[cursor++]);
 }
 while(cursor<turns.length)receipt(turns[cursor++]);
 if(!target.childNodes.length)target.append(make("p","No recorded provider calls in this thread."));
}
async function loadCompanyChat(){
 const thread=$("company-thread").value.trim();if(!thread)throw Error("thread required");
 const result=await api("/api/v2/company-chat",undefined,{"X-Council-Thread":thread});
 const a=result.assignment;const previous=$("company-chat-agent").value;
 text($("company-chat-assignment"),a?projectName(project)+" · "+a.name+" · version "+a.version:"No assigned company. Save and assign a company first.");
 selectValues($("company-chat-agent"),[{id:"",label:"Company entry agent"},...(a?.agents||[]).map(x=>({id:x.id,label:x.name+" ("+x.role+")"}))],previous);
 $("send-company-chat").disabled=!a;renderReceipts(result.history);
}
$("load-company-chat").addEventListener("click",()=>run(loadCompanyChat));
$("send-company-chat").addEventListener("click",()=>run(async()=>{
 if(!$("company-chat-attest").checked)throw Error("explicit data scope required");
 const thread=$("company-thread").value.trim(),messageText=$("company-chat-text").value.trim(),agent_id=$("company-chat-agent").value||null;if(!thread||!messageText)throw Error("message required");
 await api("/api/v2/company-chat/send",{thread,agent_id,text:messageText},{"X-Council-Scope":$("company-chat-scope").value});
 $("company-chat-text").value="";$("company-chat-attest").checked=false;await loadCompanyChat();
}));
async function loadV2Project(){
 if(!v2Available){setView("legacy");return;}await loadProviders();await loadCompanies();await loadGit();loadCompanyDraft(companyState.assigned);$("company-chat-text").value="";$("company-chat-attest").checked=false;await loadCompanyChat();setView(view);
}
function resetV2(){
 v2Projects=[];providerState={profiles:[],default:null};companyState={companies:[],assigned:null};catalogs.clear();
 resetProvider();loadCompanyDraft();$("v2-providers").replaceChildren();$("saved-company").replaceChildren();$("default-provider").replaceChildren();$("default-model").replaceChildren();$("company-model-provider").replaceChildren();$("company-model").replaceChildren();$("v2-default-status").textContent="Not configured.";
 $("company-chat-history").replaceChildren();$("company-chat-text").value="";$("company-chat-attest").checked=false;$("company-chat-agent").replaceChildren();$("send-company-chat").disabled=true;$("company-assignment").textContent="No company assigned.";$("company-chat-assignment").textContent="No assigned company.";$("discovery-status").textContent="";
 $("new-project-id").value="";$("new-project-name").value="";$("company-thread").value="company-chat";resetGit();
}
// Explicit Git metadata detection and optional initialization; never checkout.
let gitAvailable=false,gitDetected=null;
function resetGit(){gitAvailable=false;gitDetected=null;$("git-path").value="";text($("git-status"),"Git workspace not loaded.");selectValues($("git-branch"),[{id:"",label:"Use detected branch"}]);$("git-detect").disabled=true;$("git-init").disabled=true;$("git-save").disabled=true;}
function relativeGitPath(){const path=$("git-path").value.trim();if(!path||path.startsWith("/")||path.includes("\\")||path.includes(":")||path.split("/").some(s=>!s||s===".."))throw Error("relative Git folder required");return path;}
function showGitStatus(status,planned=null){
 gitDetected=status;const branches=status?.branches||[];
 selectValues($("git-branch"),[{id:"",label:"Use detected branch"},...branches],planned||"");
 if(!status){text($("git-status"),gitAvailable?"Select a relative folder and detect Git.":"Git root not configured by owner.");}
 else if(!status.is_git){text($("git-status"),status.path+" · Not a Git repository. Initialize only if intended.");}
 else{text($("git-status"),status.path+" · "+status.head_state+" · detected "+(status.branch||"no active branch")+(planned?" · planned "+planned:""));}
 $("git-detect").disabled=!gitAvailable;$("git-init").disabled=!gitAvailable||!status||status.is_git;$("git-save").disabled=!gitAvailable||!status?.is_git;
}
async function loadGit(){const result=await api("/api/v2/project-git");gitAvailable=result.available;$("git-path").value=result.settings?.path||"";showGitStatus(result.status,result.settings?.planned_branch);}
$("git-path").addEventListener("input",()=>showGitStatus(null));
$("git-detect").addEventListener("click",()=>run(async()=>{if(!gitAvailable)throw Error("root required");const path=relativeGitPath();showGitStatus(await api("/api/v2/project-git/detect",{path}));}));
$("git-init").addEventListener("click",()=>run(async()=>{const path=relativeGitPath();if(!gitAvailable||gitDetected?.path!==path||gitDetected.is_git)throw Error("detect non-Git folder first");showGitStatus(await api("/api/v2/project-git/init",{path}));}));
$("git-save").addEventListener("click",()=>run(async()=>{const path=relativeGitPath();if(!gitAvailable||gitDetected?.path!==path||!gitDetected.is_git)throw Error("detect Git first");await api("/api/v2/project-git/save",{path,branch:$("git-branch").value||null});await loadGit();}));
initPresets();resetProvider();resetAgent();resetGit();
