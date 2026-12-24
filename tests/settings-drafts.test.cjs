// Run through tests/test_settings_drafts.py, which supplies the real /api/state in SETTINGS_STATE.
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const {createRequire} = require("node:module");
const {homedir} = require("node:os");
const path = require("node:path");
const {test} = require("node:test");

const tools = process.env.SWARM_TOOLS || path.join(homedir(), ".local/share/eter-swarm-tools");
const {JSDOM, VirtualConsole} = createRequire(path.join(tools, "package.json"))("jsdom");
const root = path.resolve(__dirname, "..");
const origin = "https://studio.test";
const initial = JSON.parse(fs.readFileSync(process.env.SETTINGS_STATE, "utf8"));
const SAVED = {accent: "#123456", accent2: "rgb(1, 2, 3)", bgCanvas: "#0a0b0c", radiusPanel: "9", scrimOpacity: "0.61"};
const settle = () => new Promise(resolve => setTimeout(resolve, 20));

function localResource(url) {
  const {origin: resourceOrigin, pathname} = new URL(url);
  assert.equal(resourceOrigin, origin);
  assert.ok(pathname.startsWith("/static/"), pathname);
  return fs.readFileSync(path.join(root, pathname), "utf8");
}

// The fake server keeps its own state and applies the same rules as the real routes.
function loadPage(t, tab, {theme = {}, key = "", dispatch = true} = {}) {
  const errors = [], virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", error => errors.push(error.message));
  const {window} = new JSDOM(localResource(origin + "/static/index.html"), {
    url: origin + "/?view=supervisor", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole,
  });
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  const document = window.document;
  let socket;
  window.WebSocket = class { constructor() { socket = this; } close() {} };
  const server = {state: structuredClone(initial), key, writes: [], fail: null, gate: null};
  server.state.config.custom_theme = theme;
  server.state.antigravity_bridge.gemini_api_configured = !!key;
  const routes = {
    "/api/chat/attachment-session": () => ({formats: {}}),
    "/api/chat/claude/status": () => ({installed: true, connected: true, quota: {available: false}}),
    "/api/state": () => structuredClone(server.state),
    "/api/theme/custom": body => ({ok: true, custom_theme: server.state.config.custom_theme = body.overrides}),
    "/api/branding": body => ({ok: true, branding: Object.assign(server.state.config.branding ||= {}, body)}),
    "/api/supervisor/gemini-key": body => {
      server.key = (body.api_key || "").trim();
      server.state.config.gemini_model = body.model;
      server.state.antigravity_bridge.gemini_api_configured = !!server.key;
      return {ok: true, configured: !!server.key, model: body.model};
    },
    "/api/slots/1": body => ({ok: true, slot: Object.assign(server.state.slots.find(s => s.id === 1),
      {...body, handle: body.handle.replace("@", "").toLowerCase()})}),
  };
  window.fetch = async (url, options = {}) => {
    const body = options.body && JSON.parse(options.body);
    if (body) { server.writes.push({url, body}); await server.gate; }
    if (server.fail === url) return {ok: false, status: 500, json: async () => ({detail: "Fallo simulado con detalles privados"})};
    assert.ok(routes[url], "Ruta inesperada " + url);
    const reply = structuredClone(routes[url](body));
    return {ok: true, json: async () => reply};
  };
  for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
    const style = document.createElement("style");
    style.textContent = localResource(link.href);
    document.head.append(style);
  }
  for (const script of document.querySelectorAll("script[src]")) window.eval(localResource(script.src));
  const push = (state = server.state) => socket.onmessage({data: JSON.stringify({type: "state", state})});
  if (dispatch) push();
  document.querySelector(`[data-settings-subtab="${tab}"]`).click();
  const $ = id => document.getElementById(id);
  const type = (el, value) => {
    el.focus();
    el.value = value;
    el.dispatchEvent(new window.Event("input", {bubbles: true}));
    el.dispatchEvent(new window.Event("change", {bubbles: true}));
    el.blur();
  };
  return {window, document, server, push, $, type};
}

test("Gemini: guardar solo el modelo no borra la clave guardada", async t => {
  const {$, server, type, document} = loadPage(t, "bridge", {key: "clave-ficticia"});
  type($("geminiModelSelect"), "gemini-2.5-pro");
  $("saveGeminiKeyBtn").click();
  await settle();
  assert.equal(server.key, "clave-ficticia");
  assert.deepEqual(server.writes, []);
  assert.ok($("saveGeminiKeyBtn").disabled);
  const hint = $(($("geminiApiKeyInput").getAttribute("aria-describedby")));
  assert.match(hint.textContent, /borraría/);
  assert.ok(!document.documentElement.outerHTML.includes("clave-ficticia"));

  type($("geminiApiKeyInput"), "  otra-ficticia ");
  assert.ok(!$("saveGeminiKeyBtn").disabled);
  $("saveGeminiKeyBtn").click();
  await settle();
  assert.deepEqual(server.writes.at(-1).body, {api_key: "otra-ficticia", model: "gemini-2.5-pro"});
  assert.equal($("geminiApiKeyInput").value, "");
});

test("Gemini: sin clave guardada se omite el campo vacío y se comprueba el estado real", async t => {
  const {$, server, type, push} = loadPage(t, "bridge");
  type($("geminiModelSelect"), "gemini-2.5-pro");
  push();
  assert.equal($("geminiModelSelect").value, "gemini-2.5-pro", "el modelo elegido se conserva");
  $("saveGeminiKeyBtn").click();
  await settle();
  assert.deepEqual(server.writes, [{url: "/api/supervisor/gemini-key", body: {model: "gemini-2.5-pro"}}]);

  // Another device stored a key and this page has not heard about it.
  server.key = "clave-ficticia";
  server.state.antigravity_bridge.gemini_api_configured = true;
  $("saveGeminiKeyBtn").click();
  await settle();
  assert.equal(server.writes.length, 1);
  assert.equal(server.key, "clave-ficticia");
});

test("Gemini: carga el modelo guardado y conserva la clave escrita si falla el guardado", async t => {
  const {$, server, type, push} = loadPage(t, "bridge");
  server.state.config.gemini_model = "gemini-ficticio";
  push();
  assert.equal($("geminiModelSelect").value, "gemini-ficticio");
  server.fail = "/api/supervisor/gemini-key";
  type($("geminiApiKeyInput"), "clave-ficticia");
  $("saveGeminiKeyBtn").click();
  await settle();
  assert.equal($("geminiApiKeyInput").value, "clave-ficticia");
  assert.match($("toast").textContent, /HTTP 500/);
});

test("Tema: carga los valores guardados y solo cambia el control editado", async t => {
  const {$, server, type, push} = loadPage(t, "themes", {theme: SAVED});
  assert.equal($("tsAccent").value, "#123456");
  assert.equal($("tsAccent2").value, "#010203");
  assert.equal($("tsBgCanvas").value, "#0a0b0c");
  assert.equal($("tsRadius").value, "9");
  assert.equal($("tsRadiusVal").textContent, "9");
  assert.equal($("tsScrimVal").textContent, "0.61");
  type($("tsAccent"), "#abcdef");
  push();
  assert.equal($("tsAccent").value, "#abcdef");
  $("saveThemeStudioBtn").click();
  await settle();
  assert.deepEqual(server.state.config.custom_theme, {...SAVED, accent: "#abcdef"});
});

test("Tema: sin overrides guardados envía solo lo tocado y respeta cambios de otro dispositivo", async t => {
  const {$, server, type} = loadPage(t, "themes");
  type($("tsRadius"), "12");
  server.state.config.custom_theme = {bgCanvas: "#010101"};
  $("saveThemeStudioBtn").click();
  await settle();
  assert.deepEqual(server.state.config.custom_theme, {bgCanvas: "#010101", radiusPanel: "12"});
});

test("Tema: si la carga falla no se sobrescribe nada", async t => {
  const {$, server, type, push} = loadPage(t, "themes", {theme: SAVED, dispatch: false});
  const buttons = ["saveThemeStudioBtn", "resetThemeBtn", "exportThemeBtn"];
  const blocked = () => buttons.forEach(id => { assert.ok($(id).disabled, id); $(id).click(); });
  blocked();
  const broken = structuredClone(server.state);
  delete broken.config.custom_theme;
  push(broken);
  blocked();
  assert.match($("themeStatus").textContent, /No se pudieron cargar/);
  push();
  type($("tsAccent"), "#abcdef");
  server.fail = "/api/state";
  $("saveThemeStudioBtn").click();
  await settle();
  assert.deepEqual(server.writes, []);
  assert.equal($("tsAccent").value, "#abcdef");
  $("discardThemeBtn").click();
  assert.equal($("tsAccent").value, "#123456");
});

test("Nombres: el borrador sobrevive a las actualizaciones hasta guardarse", async t => {
  const {$, server, type, push, document} = loadPage(t, "identity");
  const field = (name, id = 1) => document.querySelector(`[data-id-${name}="${id}"]`);
  type(field("name"), "Borrador <1>");
  type($("brandUserName"), "Persona ficticia");
  server.state.slots[0].role = "Rol remoto";
  push();
  assert.equal(field("name").value, "Borrador <1>");
  assert.equal(field("role").value, "Rol remoto");
  assert.equal($("brandUserName").value, "Persona ficticia");

  server.fail = "/api/slots/1";
  document.querySelector('[data-save-identity="1"]').click();
  await settle();
  push();
  assert.equal(field("name").value, "Borrador <1>");
  assert.match(field("name").closest(".identity-unit-row").textContent, /HTTP 500/);
  server.fail = "/api/branding";
  $("saveBrandingBtn").click();
  await settle();
  push();
  assert.equal($("brandUserName").value, "Persona ficticia");

  server.fail = null;
  document.querySelector('[data-save-identity="1"]').click();
  $("saveBrandingBtn").click();
  await settle();
  assert.equal(server.state.slots[0].name, "Borrador <1>");
  assert.equal(server.state.slots[0].role, "Rol remoto");
  assert.deepEqual(server.writes.at(-1).body, {user_name: "Persona ficticia"});
  server.state.slots[0].name = "Cambio posterior";
  server.state.config.branding.user_name = "Otra persona";
  push();
  assert.equal(field("name").value, "Cambio posterior", "guardado con éxito: ya no hay borrador");
  assert.equal($("brandUserName").value, "Otra persona");
});

test("Nombres: se descartan por fila y lo escrito durante el guardado no se pierde", async t => {
  const {$, server, type, push, document} = loadPage(t, "identity");
  const field = (name, id = 1) => document.querySelector(`[data-id-${name}="${id}"]`);
  const original = field("name").value, other = field("name", 2).value;
  type(field("name"), "Temporal");
  type(field("name", 2), "Otra unidad");
  document.querySelector('[data-discard-identity="1"]').click();
  assert.equal(field("name").value, original);
  assert.equal(field("name", 2).value, "Otra unidad");
  document.querySelector('[data-discard-identity="2"]').click();
  push();
  assert.equal(field("name", 2).value, other);
  type($("brandAppName"), "Temporal");
  $("discardBrandingBtn").click();
  assert.notEqual($("brandAppName").value, "Temporal");

  let release;
  server.gate = new Promise(resolve => { release = resolve; });
  type(field("name"), "Primero");
  document.querySelector('[data-save-identity="1"]').click();
  type(field("name"), "Segundo");
  release();
  await settle();
  push();
  assert.equal(server.state.slots[0].name, "Primero");
  assert.equal(field("name").value, "Segundo");
});
