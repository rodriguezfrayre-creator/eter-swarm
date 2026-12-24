"use strict";
// Standalone Chromium check. Even static assets are served from disk, with all networking intercepted.
const assert = require("node:assert/strict");
const {createRequire} = require("node:module");
const path = require("node:path");
const tools = process.env.SWARM_TOOLS || path.join(require("node:os").homedir(), ".local/share/eter-swarm-tools");
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(tools, "browsers");
const {chromium} = createRequire(path.join(tools, "package.json"))("playwright");

async function verify(browser,width) {
  const page = await browser.newPage({viewport:{width,height:850},serviceWorkers:"block"});
  page.setDefaultTimeout(4500);
  const errors=[], calls=[];
  page.on("pageerror", e=>errors.push(e.message));
  page.on("dialog", dialog=>dialog.accept());
  await page.route("**/*", async route=>{
    const {origin,pathname} = new URL(route.request().url());
    if(origin !== "https://studio.test") return route.abort();
    if(pathname === "/api/chat/attachment-session") return route.fulfill({json:{formats:{}}});
    if(pathname.startsWith("/api/")) {
      calls.push(pathname);
      await new Promise(resolve=>setTimeout(resolve,200));
      return route.fulfill({status:500,json:{detail:"Traceback PRIVATE"}});
    }
    const file=pathname === "/" ? "index.html" : pathname.slice("/static/".length);
    if(pathname === "/" || pathname.startsWith("/static/"))
      return route.fulfill({path:path.join(__dirname,"..","static",file)});
    return route.abort();
  });
  await page.addInitScript(()=>{
    const state={
      active_project:{id:"example",name:"Prueba",cwd:"/example"}, projects:[],thread_id:"main",
      config:{theme:"sekai-eter",branding:{},custom_theme:{}},chat_messages:[],
      slots:[1,2].map(id=>({id,code:"UNIT-0"+id,name:"Unidad "+id,role:"Prueba",provider:"codex",
        runtime:{auth:{logged_in:true}},quota:{available:true,primary_free:80,secondary_free:90},recommended:{}})),
      orchestration:{state:"COMPLETED",plan:{plan_id:"demo",tasks:[],objective:"Prueba"},
        revision:1,events:[],leader_id:1,critic_id:2,allow_write:true,busy:false,can_resume:true,can_rollback:true}
    };
    window.WebSocket=class{
      constructor(){this.readyState=1;window.pushState=()=>this.onmessage({data:JSON.stringify({type:"state",state})});}
    };
  });
  await page.goto("https://studio.test/");
  await page.evaluate(()=>window.pushState());
  await page.click('[data-panel="chatOptions"]');
  for(const [id,label] of [["resumeMission","reanudar"],["rollbackMission","revertir"],["stopAllBtn","detener"]]){
    if(id==="stopAllBtn"){
      await page.keyboard.press("Escape");
      if(width<760)await page.click("#studioDrawerOpen");
    }
    const button=page.locator("#"+id);
    await button.click();
    await page.evaluate(id=>{window.pushState();document.getElementById(id).click();},id);
    assert.equal(await button.getAttribute("aria-busy"),"true");
    if(id!=="stopAllBtn") assert.ok(await page.locator("#stopAllBtn").isEnabled());
    await page.waitForFunction(label=>{
      const toast=document.getElementById("toast");
      return toast.textContent.includes(label) && getComputedStyle(toast).opacity==="1";
    },label);
    const toast=page.locator("#toast");
    assert.match(await toast.textContent(),/HTTP 500/);
    assert.doesNotMatch(await toast.textContent(),/Traceback|PRIVATE/);
    const rect=await toast.boundingBox();
    assert.ok(rect && rect.x>=0 && rect.x+rect.width<=width+1 && rect.y>=0 && rect.y+rect.height<=850,JSON.stringify(rect));
    assert.ok(await button.isEnabled());
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  }
  assert.deepEqual(calls,["/api/orchestration/resume","/api/orchestration/rollback","/api/stop-all"]);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log("OK",width,"px",calls);
}

(async()=>{
  const browser=await chromium.launch();
  try {for(const width of [390,1366]) await verify(browser,width);}
  finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
