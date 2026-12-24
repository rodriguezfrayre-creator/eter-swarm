"use strict";
const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const {createRequire} = require("node:module");
const {homedir} = require("node:os");
const path = require("node:path");
const tools = process.env.SWARM_TOOLS || path.join(homedir(), ".local/share/eter-swarm-tools");
const {JSDOM, VirtualConsole} = createRequire(path.join(tools, "package.json"))("jsdom");
const source = file => fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8");
const settle = () => new Promise(resolve => setImmediate(resolve));
const response = (data, status = 200) => ({ok: status >= 200 && status < 300, status, json:async () => data});
const secret = "Traceback /private/path api_key=abcdef";
const stopped = {ok:true,results:[{slot_id:1,status:"stopped"},{slot_id:2,status:"idle"}]};

function page(t) {
  const errors = [], virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", e => errors.push(e.message));
  const {window:w} = new JSDOM(source("index.html"), {
    url:"https://studio.test/?view=chat", runScripts:"outside-only", pretendToBeVisual:true, virtualConsole,
  });
  t.after(() => {w.close(); assert.deepEqual(errors, []);});
  const doc = w.document, $ = id => doc.getElementById(id), requests = [], timers = new Map();
  const project = {id:"demo",name:"Ejemplo",cwd:"/demo"};
  const state = {
    active_project:project,projects:[project],config:{theme:"sekai-eter",branding:{},custom_theme:{}},
    chat_messages:[],thread_id:"main",docs:{},slots:[1,2].map(id=>({
      id,code:"UNIT-0"+id,name:"Unidad "+id,role:"Prueba",provider:"codex",recommended:{},
      runtime:{auth:{logged_in:true}},quota:{available:true,primary_free:80,secondary_free:90},
    })),
    orchestration:{state:"COMPLETED",plan:{plan_id:"plan",tasks:[],objective:"Prueba"},revision:3,
      can_resume:true,can_rollback:true,events:[],leader_id:1,critic_id:2,busy:false,allow_write:true},
  };
  let socket;
  w.WebSocket = class {
    constructor() {socket = this; this.readyState = 1;}
    send() {errors.push("El cliente real no debe enviar por /ws");}
    close() {this.readyState = 3; this.onclose();}
    push(msg = {type:"state",state}) {this.onmessage({data:JSON.stringify(msg)});}
  };
  w.fetch = (url, options) => {
    if (url === "/api/chat/attachment-session") return Promise.resolve(response({formats:{}}));
    return new Promise((resolve,reject)=>requests.push({url,options,resolve,reject}));
  };
  w.confirm = () => true;
  w.HTMLDialogElement.prototype.showModal = function(){ this.open=true; };
  w.HTMLDialogElement.prototype.close = function(){ this.open=false; };
  let api;
  for (const script of doc.querySelectorAll("script[src]")) {
    w.eval(source(path.basename(new URL(script.src).pathname)));
    if (script.src.includes("/server-actions.js")) {
      const create = w.createServerActions;
      w.createServerActions = options => api = create(options);
    }
  }
  const originalTimeout = w.setTimeout, originalClear = w.clearTimeout;
  w.setTimeout = (fn,ms,...args) => {
    if (![api.WAIT_MS,1500].includes(ms)) return originalTimeout(fn,ms,...args);
    timers.set(fn, ms);
    return fn;
  };
  w.clearTimeout = k => {if(!timers.delete(k)) originalClear(k);};
  socket.push();
  function advance(delay = api.WAIT_MS) {
    const due = Array.from(timers).filter(([,ms])=>ms === delay);
    assert.ok(due.length);
    for (const [fn] of due) {timers.delete(fn); fn();}
  }
  return {w,doc,$,api,state,requests,advance,socket:()=>socket,notice:()=>$("toast").textContent};
}

test("Detener comprueba HTTP, red, cuerpo y resultados individuales sin mostrar datos internos", async t => {
  const {$,requests,notice} = page(t), stop=$("stopAllBtn");
  assert.equal($("toast").getAttribute("role"),"status");
  assert.equal($("toast").getAttribute("aria-atomic"),"true");
  for (const [reply,expected] of [
    [response({detail:secret},500), /detener.*HTTP 500/],
    [new Error(secret),/red.*detener/],
    [response({ok:false,error:secret}),/confirmar.*detener/],
    [response({ok:true,results:[{slot_id:1,status:"running"}]}),/confirmar.*detener/],
    [response({ok:true,results:[{slot_id:1,status:"stopped"}]}),/confirmar la detención/],
    [{ok:true,json:()=>{throw Error(secret);}}, /confirmar.*detener/],
    [response(stopped),/Detención confirmada/],
  ]) {
    stop.click(); stop.click();
    assert.equal(requests.length,1);
    const call=requests.shift();
    assert.equal(call.url,"/api/stop-all");
    assert.equal(stop.getAttribute("aria-busy"),"true");
    assert.ok(stop.disabled);
    if (reply instanceof Error) call.reject(reply); else call.resolve(reply);
    await settle();
    assert.match(notice(),expected);
    assert.doesNotMatch(notice(),/Traceback|private|api_key|abcdef/);
    assert.equal(stop.disabled,false);
    assert.equal(stop.hasAttribute("aria-busy"),false);
  }
});

test("Reanudar y revertir se ligan a la revisión y al hilo, Detener sigue disponible", async t => {
  const {$,requests,socket,state,notice} = page(t);
  for(const [id,action] of [["resumeMission","resume"],["rollbackMission","rollback"]]) {
    $("chatOptions").showModal();
    $(id).click();$(id).click();
    await settle();
    socket().push();
    $(id).click();
    assert.equal(requests.length,1);
    assert.equal(requests[0].url,"/api/orchestration/"+action);
    assert.deepEqual(JSON.parse(requests[0].options.body),{project_id:"demo",thread_id:"main",plan_id:"plan",revision:3});
    assert.ok($(id).disabled);
    assert.equal($("stopAllBtn").disabled,false);
    $("stopAllBtn").click();
    requests.pop().resolve(response(stopped));
    await settle();
    state.orchestration.revision++;
    socket().push();
    assert.equal($(id).disabled,false);
    state.orchestration.revision--;
    socket().push();
    assert.ok($(id).disabled);
    requests.pop().resolve(response({detail:secret},409));
    await settle();
    assert.match(notice(),/HTTP 409/);
    assert.ok($("chatOptions").contains($("toast")));
    assert.equal($(id).disabled,false);
    $(id).click();
    await settle();
    requests.pop().resolve(response({ok:true}));
    await settle();
    assert.match(notice(),action==="resume"?/Revisa la nueva versión/:/Respaldo restaurado/);
  }
});

test("reemplazar controles de unidad y Detener conserva solo los bloqueos correspondientes", async t => {
  const {doc,$,requests,state,socket} = page(t);
  $("showProgressBtn").click();
  const reserve=id=>doc.querySelector(`[data-toggle-reserve="${id}"]`);
  const old=reserve(1);
  old.click();
  state.slots[0].name="Cambio de nombre";
  socket().push();
  assert.notEqual(reserve(1),old);
  assert.ok(reserve(1).disabled);
  assert.equal(reserve(2).disabled,false);
  reserve(1).click();reserve(2).click();
  assert.equal(requests.length,2);
  $("stopAllBtn").click();
  const replacement=$("stopAllBtn").cloneNode(true);
  $("stopAllBtn").replaceWith(replacement);
  await settle();
  assert.ok(replacement.disabled);
  replacement.click();
  assert.equal(requests.length,3);
  requests[0].resolve(response({ok:true}));
  requests[2].resolve(response(stopped));
  await settle();
  assert.equal(reserve(1).disabled,false);
  assert.ok(reserve(2).disabled);
  assert.equal(replacement.disabled,false);
  replacement.click();
  assert.equal(requests.length,4);
  requests[1].resolve(response({ok:true}));requests[3].resolve(response(stopped));
  await settle();
});

test("corte tras enviar, estado antiguo, reconexión y respuesta tardía", async t => {
  const {$,requests,notice,socket,advance}=page(t), old=socket();
  $("stopAllBtn").click();
  old.close();
  old.push();
  assert.match(notice(),/Resultado desconocido.*Comprueba el estado/);
  assert.ok($("stopAllBtn").disabled);
  requests[0].resolve(response(stopped));
  advance(1500);
  socket().onopen();
  old.push();socket().push({type:"state",state:{}});
  await settle();
  assert.ok($("stopAllBtn").disabled);
  socket().push();
  await settle();
  assert.equal($("stopAllBtn").disabled,false);
  assert.doesNotMatch(notice(),/confirmada/);
  assert.equal(requests.length,1);
  socket().close();
  $("stopAllBtn").click();
  await settle();
  assert.equal(requests.length,1);
  assert.match(notice(),/Sin conexión.*detener/);
});

test("tiempo máximo de Detener, sin reenvío ni éxito tardío", async t => {
  const {$,requests,advance,notice}=page(t);
  $("stopAllBtn").click();
  advance();
  await settle();
  assert.match(notice(),/Resultado desconocido.*antes de repetir/);
  assert.equal($("stopAllBtn").disabled,false);
  requests[0].resolve(response(stopped));
  await settle();
  assert.equal(requests.length,1);
  assert.doesNotMatch(notice(),/confirmada/);
});

function command(){
  const target=["demo","main","plan",3];
  const before={action:"pause",target,version:8,value:"active"};
  return {action:"pause",target,control:"#refreshAuthBtn",payload:"test",label:"pausar",before,expected:"paused"};
}

test("socket simulado sin acuse, sin conexión y corte sin volver a sincronizar", async t=>{
  const {api,$,advance,notice}=page(t), sent=[];
  const ws={readyState:3,send:msg=>sent.push(msg)};
  await assert.rejects(api.send(ws,command()),/Sin conexión/);
  assert.equal(sent.length,0);
  ws.readyState=1;
  const cmd={...command(),before:null};
  const first=api.send(ws,cmd);
  assert.equal(notice(),"Solicitud enviada");
  await assert.rejects(api.send(ws,cmd),/sigue en curso/);
  api.observe({...command().before,version:9,value:"paused"});
  assert.ok($("refreshAuthBtn").disabled);
  advance();
  await assert.rejects(first,/Resultado desconocido/);
  assert.equal($("refreshAuthBtn").disabled,false);
  const second=api.send(ws,command());
  api.disconnected();
  assert.match(notice(),/desconocido/);
  assert.ok($("refreshAuthBtn").disabled);
  advance();
  await assert.rejects(second,/Comprueba el estado/);
  assert.equal($("refreshAuthBtn").disabled,false);
  assert.equal(sent.length,2);
});

test("solo una transición posterior, inequívoca y del mismo destino confirma un envío simulado", async t=>{
  const {api,$}=page(t), cmd=command(), valid={...cmd.before,version:9,value:"paused"};
  api.observe(valid);
  const ws={readyState:1,send(){api.observe(valid);}};
  const pending=api.send(ws,cmd);
  for(const event of [{...valid,version:8},{...valid,version:6},{...valid,action:"cancel"},
      {...valid,target:["demo","other","plan",3]},{...valid,target:["demo","main","other",3]},
      {...valid,target:null},{...valid,version:undefined},{...valid,value:"active"}]){
    api.observe(event);await settle();
    assert.ok($("refreshAuthBtn").disabled);
  }
  api.observe(valid);
  assert.equal(await pending,valid);
  assert.equal($("refreshAuthBtn").disabled,false);
  const failed=api.send(ws,cmd);
  api.observe({...valid,error:true});
  await assert.rejects(failed,/No se pudo pausar/);
  assert.equal($("refreshAuthBtn").disabled,false);
});

test("un error de red conserva el borrador y libera el formulario tras dos envíos", async t=>{
  const {w,$,requests,socket,notice}=page(t);
  $("toggleDocEditor").click();
  $("docEditor").value="Borrador";
  $("docEditor").dispatchEvent(new w.Event("input"));
  $("saveDocBtn").click();$("saveDocBtn").click();
  socket().push();
  requests[0].reject(Error(secret));
  await settle();
  assert.equal(requests.length,1);
  assert.equal($("docEditor").value,"Borrador");
  assert.equal($("saveDocBtn").disabled,false);
  assert.match(notice(),/red.*documento/);
});

test("enviar y aprobar mantienen su protección y el borrador en un rechazo del servidor", async t=>{
  const {w,$,socket,state,requests}=page(t);
  for(const approve of [false,true]){
    state.orchestration.state=approve?"WAITING_APPROVAL":"IDLE";
    socket().push();
    $("chatInput").value=approve?"":"Texto del chat";
    $("chatInput").dispatchEvent(new w.Event("input"));
    const b=$(approve?"approvePlanBtn":"chatSendBtn");
    b.click();b.click();await settle();
    assert.equal(requests.length,1);
    const req=requests.shift();
    assert.equal(req.url,"/api/chat");
    assert.equal(JSON.parse(req.options.body).action,approve?"approve":"message");
    req.resolve(response({detail:secret},409));await settle();
    assert.equal($("chatInput").value,approve?"":"Texto del chat");
    assert.equal(b.disabled,false);
  }
});

test("un formulario de proyecto conserva nombre y ruta en un 422 y se puede volver a enviar",async t=>{
  const {w,$,requests,notice}=page(t);
  $("newProjectDialog").showModal();
  $("npNameInput").value="Mi borrador";
  $("npCwdInput").value="/ficticio";
  const submit=()=>$("newProjectForm").dispatchEvent(new w.Event("submit",{bubbles:true,cancelable:true}));
  submit();submit();
  assert.equal(requests.length,1);
  assert.equal(requests[0].url,"/api/projects");
  assert.ok($("submitProjectDialogBtn").disabled);
  assert.equal($("cancelProjectDialogBtn").disabled,false);
  requests.shift().resolve(response({detail:[{msg:secret}]},422));await settle();
  assert.match(notice(),/proyecto.*422/);
  assert.doesNotMatch(notice(),/Traceback|private/);
  assert.equal($("npNameInput").value,"Mi borrador");
  assert.equal($("npCwdInput").value,"/ficticio");
  assert.ok($("newProjectDialog").open);
  submit();
  requests.shift().resolve(response({id:"demo",name:"Mi borrador"}));await settle();
  assert.equal($("newProjectDialog").open,false);
});

test("guardar ajustes no interfiere con verificar cuentas ni detiene la escritura",async t=>{
  const {w,$,requests,notice,socket}=page(t);
  $("saveCwdBtn").click();$("saveCwdBtn").click();
  $("qualityGatesInput").value="editar mientras se guarda";
  $("qualityGatesInput").dispatchEvent(new w.Event("input"));
  socket().push();
  assert.equal($("refreshAuthBtn").disabled,false);
  $("refreshAuthBtn").click();
  assert.equal(requests.length,2);
  requests[1].resolve(response({ok:true,slots:{}}));await settle();
  assert.ok($("saveCwdBtn").disabled);
  requests[0].resolve(response({ok:false,detail:secret}));await settle();
  assert.match(notice(),/confirmar.*directorio/);
  assert.equal($("qualityGatesInput").value,"editar mientras se guarda");
  assert.equal($("saveCwdBtn").disabled,false);
});

test("Cancelar distingue un plan ausente y no cambia el estado de enviar",async t=>{
  const {$,state,requests,socket,notice}=page(t);
  state.orchestration.state="WAITING_APPROVAL";
  socket().push();
  $("cancelPlanBtn").click();$("cancelPlanBtn").click();
  assert.equal(requests.length,1);
  assert.equal(requests[0].url,"/api/orchestration/cancel");
  assert.equal($("chatSendBtn").getAttribute("aria-busy"),"false");
  assert.equal($("stopAllBtn").disabled,false);
  requests[0].resolve(response({ok:true,cancelled:false}));await settle();
  assert.match(notice(),/Ya no hay/);
  assert.equal($("cancelPlanBtn").disabled,false);
});

test("la revisión SSH no bloquea el panel y una respuesta antigua no autoriza lo editado",async t=>{
  const {w,$,requests}=page(t);
  $("sshTarget").add(new w.Option("Equipo de prueba","test"));
  $("sshTarget").value="test";
  $("sshScript").value="ejemplo";
  $("sshPrepare").click();$("sshPrepare").click();
  assert.equal(requests.length,1);
  assert.equal(requests[0].url,"/api/remote/test/plan");
  assert.ok($("sshPrepare").disabled);
  assert.equal($("sshDiagnose").disabled,false);
  assert.equal($("sshScript").disabled,false);
  $("sshScript").value="otro texto";
  $("sshScript").dispatchEvent(new w.Event("input"));
  requests[0].resolve(response({token:"simulado",host:{id:"test"}}));await settle();
  assert.equal($("sshScript").value,"otro texto");
  assert.ok($("sshApprove").disabled);
  assert.match($("sshNotice").textContent,/cambió/);
});
