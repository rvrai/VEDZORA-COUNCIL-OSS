/** Actual browser, actual local HTTP controller, injected bounded synthetic provider.
 * Run through browser_e2e.py. No remote requests, no actual provider credentials.
 */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||"playwright");
const {COUNCIL_E2E_URL,COUNCIL_E2E_TOKEN,COUNCIL_E2E_ARTIFACTS}=process.env;
if(COUNCIL_E2E_ARTIFACTS)fs.mkdirSync(COUNCIL_E2E_ARTIFACTS,{recursive:true});
if(!COUNCIL_E2E_URL||!/^http:\/\/127\.0\.0\.1:\d+$/.test(COUNCIL_E2E_URL)||!COUNCIL_E2E_TOKEN)throw Error("Run the isolated fixture launcher");
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.COUNCIL_TEST_CHROMIUM?{executablePath:process.env.COUNCIL_TEST_CHROMIUM}:{}),args:["--no-sandbox"]});
 try{
  const context=await browser.newContext({viewport:{width:1280,height:820}});
  await context.route("**/*",route=>new URL(route.request().url()).origin===COUNCIL_E2E_URL?route.continue():route.abort());
  const page=await context.newPage();const errors=[];page.on("pageerror",err=>errors.push(err.name));
  const button=name=>page.getByRole("button",{name,exact:true});
  const control=id=>page.locator("#"+id);
  async function capture(name){if(COUNCIL_E2E_ARTIFACTS){await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:path.join(COUNCIL_E2E_ARTIFACTS,name+".png"),fullPage:true,animations:"disabled"});}}
  async function idle(){await page.waitForFunction(()=>!document.getElementById("project").disabled);}
  async function click(name){await button(name).click();await idle();}
  async function fill(id,value){await control(id).fill(value);}
  async function select(id,value){await control(id).selectOption(value);}
  async function visibleText(id,value){
   try{await page.waitForFunction(({id,value})=>document.getElementById(id).textContent.includes(value),{id,value});}
   catch(error){
    // Only bounded UI state from this synthetic fixture, never raw DOM, inputs,
    // provider payloads, token, key, network URL, or arbitrary exception text.
    const diagnostic=await page.evaluate(()=>{
     const root=document.getElementById("company-chat-history"),status=document.getElementById("message").textContent;
     const known=["","Request running; recorded activity updates after completion.","Request rejected or held. Check the selected profile, scope or required fields.","State unavailable; retry.","Locked."];
     return {uiStatus:known.includes(status)?status:"other status",ownerRows:root.querySelectorAll(".owner-message").length,
       receiptRows:root.querySelectorAll(".agent-receipt").length,receiptStatuses:Array.from(root.querySelectorAll(".receipt-status")).slice(0,16).map(x=>["completed","failed"].includes(x.dataset.status)?x.dataset.status:"other"),
       sendDisabled:document.getElementById("send-company-chat").disabled};
    });
    console.error("Synthetic UI wait failed",id,JSON.stringify(diagnostic), "pageErrorCount",errors.length);
    throw error;
   }
  }
  await page.goto(COUNCIL_E2E_URL);await fill("token",COUNCIL_E2E_TOKEN);await click("Unlock");
  assert.equal(await control("workspace").isVisible(),true);
  const original=await control("project").inputValue();
  await click("Settings");await fill("new-project-id","e2e-project");await fill("new-project-name","Synthetic UI test");await click("Create project");
  assert.equal(await control("project").inputValue(),"e2e-project");
  await click("Settings");
  await fill("provider-id","disabled-fixture");await fill("provider-label","Disabled test provider");await select("provider-kind","openai");await fill("provider-key","synthetic-write-only-key");await click("Save provider");
  assert.equal(await control("provider-key").inputValue(),"");await visibleText("v2-providers","Disabled test provider");assert.ok(!(await page.locator("body").innerText()).includes("synthetic-write-only-key"));
  await select("default-provider","local-qwen");await click("Discover models");await select("default-model","qwen3-1.7b-q4km");await click("Set default");await visibleText("v2-default-status","local-qwen / qwen3-1.7b-q4km");
  await fill("git-path","fixture-repository");await click("Detect Git and branches");await visibleText("git-status","Not a Git repository");await click("Initialize Git locally");await visibleText("git-status","unborn");await click("Save Git plan");await visibleText("git-status","unborn");await capture("01-settings-synthetic");
  await click("Company Builder");
  await fill("company-id","e2e-team");await fill("company-name","Synthetic engineering");
  await fill("company-agent-id","lead");await fill("company-agent-name","Lead");await select("company-role-preset","CTO");await select("skill-preset","Architecture");await click("Add skill");await fill("monitor-custom","Synthetic check");await click("Add custom monitor");await click("Add agent to draft");
  await visibleText("company-agents","Lead");await fill("company-agent-id","child");await fill("company-agent-name","Tester");await select("company-role-preset","Tester");await select("company-parent","lead");await select("company-model-provider","local-qwen");await control("discover-agent-models").click();await idle();
  await select("company-model","qwen3-1.7b-q4km");await click("Add agent to draft");
  await select("company-entry","lead");await select("company-from","lead");await select("company-to","child");await click("Add directed handoff");
  await click("Save company version");await click("Assign saved version to project");await visibleText("company-assignment","Synthetic engineering · version 1");await capture("02-company-synthetic");
  await click("Company chat");await fill("company-thread","e2e-thread");await click("Load thread");await fill("company-chat-text","Suggest a fictional UI improvement.");await control("company-chat-attest").check();
  const pendingSend=page.waitForResponse(r=>{const u=new URL(r.url());return u.origin===COUNCIL_E2E_URL&&u.pathname==="/api/v2/company-chat/send"&&r.request().method()==="POST";});
  await click("Send advisory message");const sendResponse=await pendingSend;assert.equal(sendResponse.status(),200,"Synthetic company chat HTTP status");
  const sent=await sendResponse.json();
  assert.deepEqual(sent.turns?.map(t=>({agent_id:t.agent_id,status:t.status})),[{agent_id:"lead",status:"completed"},{agent_id:"child",status:"completed"}],"Synthetic provider receipt statuses");
  await visibleText("company-chat-history","Fixture proposal text");
  const receipts=control("company-chat-history").locator(".agent-receipt");assert.equal(await receipts.count(),2);assert.match(await control("company-chat-history").locator(".owner-message").innerText(),/Suggest a fictional UI improvement/);
  assert.match(await receipts.nth(0).innerText(),/Lead.*local-qwen/s);assert.match(await receipts.nth(1).innerText(),/Tester.*local-qwen/s);await capture("03-chat-synthetic");
  await select("project",original);await idle();await click("Company chat");assert.equal(await control("company-chat-history").locator(".agent-receipt").count(),0);
  await select("project","e2e-project");await idle();await fill("company-thread","e2e-thread");await click("Load thread");assert.equal(await receipts.count(),2);
  await select("palette","forest");assert.equal(await page.locator("html").getAttribute("data-palette"),"forest");
  await page.setViewportSize({width:390,height:844});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  await click("Lock");assert.equal(await control("workspace").isVisible(),false);assert.equal(await control("provider-key").inputValue(),"");
  assert.deepEqual(errors,[]);console.log("PASS: actual browser and HTTP, injected synthetic provider; setup, Git, company, receipts, isolation, palette, lock.");
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
