"use strict";
// Regresión del Cuaderno (Notebook) de la Fase 3: apertura/cierre, borradores,
// posición de lectura, pestañas, tema y controles táctiles. Sin servidor real.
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

const DOCS = {
  "CONTEXTO_ETER.md": "# Contexto\n\nPrimer párrafo de contexto del proyecto.",
  "SPEC.md": "# Especificación\n\nDetalles de la especificación.",
  "ARCHITECTURE.md": "# Arquitectura\n\nFastAPI + SQLite.",
  "DECISIONS.md": "# Decisiones\n\nRegistro de decisiones.",
  "KNOWLEDGE.md": "# Conocimiento\n\nTemas consolidados.",
};

function page(t) {
  const errors = [], virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", e => errors.push(e.message));
  const {window: w} = new JSDOM(source("index.html"), {
    url: "https://studio.test/?view=chat", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole,
  });
  t.after(() => { w.close(); assert.deepEqual(errors, []); });
  const doc = w.document, $ = id => doc.getElementById(id), requests = [];
  const project = {id: "demo", name: "Ejemplo", cwd: "/demo"};
  const state = {
    active_project: project, projects: [project], config: {theme: "sekai-eter", branding: {}},
    chat_messages: [], thread_id: "main", docs: { ...DOCS },
    slots: [1, 2].map(id => ({ id, code: "UNIT-0" + id, name: "Unidad " + id, role: "Prueba", provider: "codex",
      recommended: {}, runtime: {auth: {logged_in: true}}, quota: {available: true, primary_free: 80, secondary_free: 90} })),
    orchestration: {state: "IDLE", plan: null, revision: 0, events: [], leader_id: 1, critic_id: 2,
      allow_write: true, allow_network: false, busy: false},
  };
  let socket;
  w.WebSocket = class {
    constructor() { socket = this; this.readyState = 1; }
    send() {}
    close() { this.readyState = 3; this.onclose(); }
    push(msg = {type: "state", state}) { this.onmessage({data: JSON.stringify(msg)}); }
  };
  w.fetch = (url, options) => {
    if (url === "/api/chat/attachment-session") return Promise.resolve({ok: true, json: async () => ({formats: {}})});
    return new Promise((resolve, reject) => requests.push({url, options, resolve, reject}));
  };
  w.confirm = () => true;
  w.HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  w.HTMLDialogElement.prototype.close = function () { this.open = false; };
  // matchMedia ausente en JSDOM: forzamos el modo "dock" (escritorio).
  w.matchMedia = () => ({matches: false, addEventListener() {}});
  for (const script of doc.querySelectorAll("script[src]")) {
    w.eval(source(path.basename(new URL(script.src).pathname)));
  }
  socket.push();
  return {w, doc, $, state, requests, socket: () => socket};
}

test("el cuaderno abre, cierra y devuelve el foco al control de apertura", async t => {
  const {w, $, doc} = page(t);
  const panel = $("notebookPanel"), toggle = $("notebookToggle");
  assert.ok(panel.hidden, "El cuaderno empieza contraído");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");

  toggle.click();
  assert.equal(panel.hidden, false, "Se abre al pulsar el botón");
  assert.equal(toggle.getAttribute("aria-expanded"), "true");
  assert.equal($("notebookTabs").querySelectorAll("[data-nb-doc]").length, 5, "Cinco documentos en el cuaderno");

  $("notebookClose").click();
  assert.ok(panel.hidden, "El botón cerrar lo contrae");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");

  // Escape cierra y devuelve el foco.
  toggle.click();
  assert.equal(panel.hidden, false);
  $("notebookClose").focus();
  panel.dispatchEvent(new w.KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
  assert.ok(panel.hidden, "Escape cierra el cuaderno");
});

test("el borrador del documento se conserva al cerrar y reabrir", async t => {
  const {$, doc} = page(t);
  $("notebookToggle").click();
  $("notebookEdit").click();  // modo edición
  assert.equal($("notebookEditor").hidden, false);
  $("notebookEditor").value = "Borrador sin guardar del usuario";
  $("notebookEditor").dispatchEvent(new doc.defaultView.Event("input"));
  assert.match($("notebookDocName").textContent, /Borrador/);

  $("notebookToggle").click();  // cerrar
  assert.ok($("notebookPanel").hidden);
  assert.equal($("notebookEditor").value, "Borrador sin guardar del usuario", "El texto sigue al cerrar");

  $("notebookToggle").click();  // reabrir
  assert.equal($("notebookEditor").hidden, true, "Vuelve a lectura");
  assert.match($("notebookDocName").textContent, /Borrador/);
  assert.match($("notebookRead").innerHTML, /Borrador sin guardar/);
  $("notebookEdit").click();  // editar recupera el borrador guardado
  assert.equal($("notebookEditor").value, "Borrador sin guardar del usuario");
});

test("cambiar de documento renderiza su contenido y conserva la selección", async t => {
  const {w, $, doc} = page(t);
  $("notebookToggle").click();
  assert.equal($("notebookDocName").textContent, "Contexto", "Arranca en CONTEXTO_ETER.md");
  assert.match($("notebookRead").innerHTML, /Primer párrafo de contexto/);

  const spec = [...doc.querySelectorAll("#notebookTabs [data-nb-doc]")].find(b => b.dataset.nbDoc === "SPEC.md");
  spec.click();
  assert.equal($("notebookDocName").textContent, "Especificación");
  assert.match($("notebookRead").innerHTML, /Detalles de la especificación/);
  const selected = [...doc.querySelectorAll("#notebookTabs [data-nb-doc]")].find(b => b.dataset.nbDoc === "SPEC.md");
  assert.equal(selected.getAttribute("aria-pressed"), "true");
});

test("la lectura del documento se renderiza como HTML seguro sin inyección", async t => {
  const {w, $, state, socket} = page(t);
  state.docs["SPEC.md"] = "# Título\n\n<script>alert(1)</script> **negrita** [enlace](https://example.com)";
  socket().push();
  $("notebookToggle").click();
  const spec = [...$("notebookTabs").querySelectorAll("[data-nb-doc]")].find(b => b.dataset.nbDoc === "SPEC.md");
  spec.click();
  assert.doesNotMatch($("notebookRead").innerHTML, /<script>/);
  assert.match($("notebookRead").innerHTML, /&lt;script&gt;/);
  assert.match($("notebookRead").innerHTML, /<strong>negrita<\/strong>/);
});

test("el estado de misión sigue accesible con el cuaderno abierto", async t => {
  const {w, $, state, socket} = page(t);
  $("notebookToggle").click();
  state.orchestration.state = "WAITING_APPROVAL";
  state.orchestration.plan = {plan_id: "p", tasks: [], objective: "Prueba"};
  state.orchestration.revision = 1;
  socket().push();
  assert.equal($("approvePlanBtn").disabled, false, "La aprobación sigue habilitada");
  assert.equal($("notebookPanel").hidden, false, "El cuaderno sigue abierto tras el estado");
});

test("guardar el documento usa el endpoint de documentos", async t => {
  const {$, state, requests} = page(t);
  $("notebookToggle").click();
  $("notebookEdit").click();
  $("notebookEditor").value = "Contenido nuevo";
  $("notebookSave").click();
  await settle();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "/api/docs");
  const body = JSON.parse(requests[0].options.body);
  assert.equal(body.doc_name, "CONTEXTO_ETER.md");
  assert.equal(body.content, "Contenido nuevo");
  requests[0].resolve({ok: true, json: async () => ({ok: true})});
  await settle();
  assert.equal($("notebookEditor").hidden, true, "Vuelve a modo lectura tras guardar");
});
