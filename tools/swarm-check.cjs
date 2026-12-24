#!/usr/bin/env node
// Smoke tests against the served entry point. No credentials, production state or live missions.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {spawnSync} = require("node:child_process");
const {createRequire} = require("node:module");
const tools = process.env.SWARM_TOOLS || path.join(require("node:os").homedir(), ".local/share/eter-swarm-tools");
const lib = createRequire(path.join(tools, "package.json"));
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(tools, "browsers");
const bins = path.join(tools, "node_modules/.bin");
const pythonBin = fs.existsSync(".venv/bin/python") ? path.resolve(".venv/bin") : path.join(tools, "python/bin");
process.env.PATH = [bins, pythonBin, process.env.PATH].join(path.delimiter);
const pinned = path.join(bins, "node");
if (fs.existsSync(pinned) && fs.realpathSync(pinned) !== fs.realpathSync(process.execPath)) {
  const child = spawnSync(pinned, process.argv.slice(1), {stdio:"inherit"});
  if (child.error) throw child.error;
  process.exit(child.status ?? 1);
}
const cmd = process.argv[2] || "doctor";
const origin = "http://studio.test";
const root = path.resolve("static");

function exec(name, args) {
  // Piped Node subprocesses need socketpair(), unavailable in a network-disabled turn.
  const result = spawnSync(name, args, {stdio:"inherit"});
  if (result.error || result.status !== 0) {
    throw new Error(name+" "+(result.error?.message || "exit="+result.status));
  }
}

function doctor() {
  console.log("Node",process.version,process.execPath);
  for (const bin of ["npm","npx","pnpm","tsc","eslint","prettier","vite","esbuild","playwright","python","uv","git","rg"]) {
    process.stdout.write(bin+" ");
    exec(bin,["--version"]);
  }
  if (fs.existsSync("hierarchy.py")) {
    exec("python",["-c","import fastapi, pytest, httpx; print('FastAPI',fastapi.__version__,'pytest',pytest.__version__,'httpx',httpx.__version__)"]);
    exec("ruff",["--version"]);
  }
  for (const mod of ["jsdom","axe-core","playwright"]) console.log(mod,lib(mod+"/package.json").version);
  const engines = fs.readdirSync(process.env.PLAYWRIGHT_BROWSERS_PATH);
  const chrome = engines.find(x=>x.startsWith("chromium_headless_shell-"));
  assert(chrome,"Falta Chromium. Ejecuta tools/install_checks.py");
  console.log("Chromium instalado",chrome);
}

function fileFor(url) {
  const u = new URL(url,origin);
  assert.equal(u.origin,origin,"Recurso externo inesperado");
  assert(u.pathname === "/" || u.pathname.startsWith("/static/"),"Ruta inesperada: "+u.pathname);
  const file = fs.realpathSync(u.pathname==="/" ? "static/index.html" : "."+decodeURIComponent(u.pathname));
  assert(file.startsWith(root+path.sep), "Ruta fuera de static");
  return file;
}

function fakeSocket() {
  window.WebSocket = class {
    constructor() {
      window.dispatchStudio = state => this.onmessage({data:JSON.stringify({type:"state",state})});
    }
    close() {}
  };
}

function fixture(waiting=false) {
  const project = {id:"example",name:"Proyecto de ensayo",cwd:"/example"};
  const tasks = [{task_id:"t1",role:"Worker",instruction:"Comprobar la página",status:"pending",dependencies:[],output:null}];
  return {
    active_project:project, projects:[project], config:{theme:"sekai-eter",branding:{}},
    chat_messages:waiting ? [{id:"demo",project_id:project.id,role:"leader",content:"Plan de ensayo",created_at:1}] : [],
    slots:[1,2,3].map(id=>({id,code:"UNIT-0"+id,provider:"codex",name:"Unidad "+id,role:"Prueba",
      recommended:{},quota:{available:true,primary_free:80,secondary_free:90},runtime:{auth:{logged_in:true}}})),
    orchestration:{state:waiting?"WAITING_APPROVAL":"IDLE",plan:waiting?{plan_id:"demo",objective:"Prueba",tasks}:null,
      revision:waiting?1:0,events:[],leader_id:1,critic_id:2,allow_write:true,allow_network:false,busy:false}
  };
}

function ui() {
  const {JSDOM, VirtualConsole} = lib("jsdom");
  const errors = [];
  const consoleSink = new VirtualConsole();
  consoleSink.on("jsdomError", e=>errors.push(e.message));
  const {window:w} = new JSDOM(fs.readFileSync(fileFor("/"),"utf8"),{
    url:origin+"/?view=chat",runScripts:"outside-only",pretendToBeVisual:true,virtualConsole:consoleSink
  });
  try {
    const doc=w.document;
    const el=id=>{const item=doc.getElementById(id);assert(item,"Falta #"+id);return item;};
    const ids=[...doc.querySelectorAll("[id]")].map(e=>e.id);
    assert.equal(new Set(ids).size,ids.length,"IDs repetidos");
    for(const link of doc.querySelectorAll('link[rel="stylesheet"]')) {
      const css=fs.readFileSync(fileFor(link.href),"utf8");
      assert(css.trim(),"Hoja vacía: "+link.href);
      const style=doc.createElement("style");
      style.textContent=css;
      doc.head.append(style);
    }
    w.fetch=async url=>{
      assert.equal(url,"/api/chat/attachment-session");
      return {ok:true,json:async()=>({formats:{}})};
    };
    w.eval("("+fakeSocket.toString()+")()");
    for (const tag of doc.querySelectorAll("script[src]")) {
      const file=fileFor(tag.src);
      exec(process.execPath,["--check",file]);
      w.eval(fs.readFileSync(file,"utf8")+"\n//# sourceURL="+tag.src);
    }
    w.dispatchStudio(fixture());
    assert(!el("chatSendBtn").disabled,"No se puede enviar");
    assert(el("approvePlanBtn").disabled,"No debe aprobar sin plan");
    w.dispatchStudio(fixture(true));
    assert(!el("approvePlanBtn").disabled,"No se habilitó la aprobación");
    el("chatAllowWriteChk").click();
    assert(el("approvePlanBtn").disabled,"Cambio de permisos sin revisión");
    el("showProgressBtn").click();
    assert.equal(doc.querySelectorAll("#squadGrid .slot-card").length,3);
    assert.deepEqual(errors,[]);
    console.log("OK · HTML, CSS, JavaScript, chat, aprobación, permisos y escuadrón (DOM con datos de prueba).");
  } finally {w.close();}
}

async function browser() {
  const {chromium} = lib("playwright");
  const output = process.argv[3];
  if (output) fs.mkdirSync(output,{recursive:true});
  const b=await chromium.launch({timeout:12000});
  try {
    for (const width of [390,1366]) {
      const p=await b.newPage({viewport:{width,height:850},serviceWorkers:"block"});
      const errors=[];
      p.on("pageerror", e=>errors.push(e.message));
      await p.route("**/*",async r=>{
        if(r.request().url()===origin+"/api/chat/attachment-session")
          return r.fulfill({json:{formats:{}}});
        try {await r.fulfill({path:fileFor(r.request().url())});}
        catch(e){errors.push(e.message);await r.abort();}
      });
      await p.addInitScript(fakeSocket);
      await p.goto(origin+"/?view=chat");
      await p.evaluate(s=>window.dispatchStudio(s),fixture());
      await p.waitForSelector("#chatSendBtn:enabled",{timeout:4000});
      await p.evaluate(()=>document.fonts.ready);
      for(const view of ["chat","squad"]) {
        if(view==="squad") await p.click("#showProgressBtn",{timeout:4000});
        assert(await p.isVisible("#view-"+view),"Vista no visible: "+view);
        assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),"Desbordamiento horizontal: "+view+" "+width);
        if(output) await p.screenshot({path:path.join(output,view+"-"+width+".png")});
      }
      assert.deepEqual(errors,[]);
      console.log("OK · Chromium",b.version(),width+"px · chat y escuadrón (datos de prueba)");
      await p.close();
    }
  } finally {await b.close();}
}

async function main() {
  if(cmd==="doctor")return doctor();
  if(cmd==="ui")return ui();
  if(cmd==="browser")return browser();
  if(cmd==="test"){
    ui();
    console.log("Pruebas sin red, excepto el servidor HTTP de preview");
    exec("python",["tools/run_baseline.py","--poll-selector","-q","--timeout=30",
                   "--deselect=tests/test_phase3.py::test_preview_manager_start_serve_and_stop"]);
    return;
  }
  throw new Error("Uso: swarm-check doctor | ui | test | browser [directorio_de_capturas]");
}
main().catch(e=>{console.error(e.stack);process.exitCode=1;});
