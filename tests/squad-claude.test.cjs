// Run through tests/test_squad_claude.py, which supplies the real /api/state in SQUAD_STATE.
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
const state = JSON.parse(fs.readFileSync(process.env.SQUAD_STATE, "utf8"));

function localResource(url) {
  const {origin: resourceOrigin, pathname} = new URL(url);
  assert.equal(resourceOrigin, origin);
  assert.ok(pathname.startsWith("/static/"), pathname);
  return fs.readFileSync(path.join(root, pathname), "utf8");
}

function loadPage(t, quota = {available:false}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", error => errors.push(error.message));
  const {window} = new JSDOM(localResource(origin + "/static/index.html"), {
    url: origin + "/?view=squad", runScripts: "outside-only", pretendToBeVisual: true, virtualConsole,
  });
  t.after(() => { window.close(); assert.deepEqual(errors, []); });
  let socket;
  window.WebSocket = class { constructor() { socket = this; } close() {} };
  const requests = [];
  window.fetch = async url => {
    requests.push(url);
    if (url === "/api/chat/attachment-session") return {ok: true, json: async () => ({formats: {}})};
    if (url === "/api/chat/claude/status") return {ok: true, json: async () => ({installed: true, connected: true, quota})};
    return {ok: false, status: 404, json: async () => ({detail: "No existe"})};
  };
  for (const link of window.document.querySelectorAll('link[rel="stylesheet"]')) {
    const style = window.document.createElement("style");
    style.textContent = localResource(link.href);
    window.document.head.append(style);
  }
  for (const script of window.document.querySelectorAll("script[src]")) window.eval(localResource(script.src));
  socket.onmessage({data: JSON.stringify({type: "state", state})});
  return {window, document: window.document, requests};
}

const sheetFields = doc => [...doc.querySelectorAll("#focusSplitContainer .unit-access [data-fact], #focusSplitContainer .unit-access [data-access]")]
  .map(el => el.dataset.fact || el.dataset.access);
const accessText = doc => Object.fromEntries([...doc.querySelectorAll("#focusSplitContainer [data-access]")]
  .map(el => [el.dataset.access, el.querySelector("dd").textContent]));
const expected = (value, perMission) => value == null ? "Sin dato" : !value ? "No" : perMission ? "Sí · si la misión lo aprueba" : "Sí";

test("Claude aparece en Escuadrón y abre su ficha con los campos de las demás unidades", async t => {
  const {window, document, requests} = loadPage(t);
  document.querySelector('[data-view="squad"]').click();
  const card = document.querySelector('#squadGrid [data-slot="8"]');
  assert.ok(card, "Claude no aparece en el escuadrón");
  assert.equal(card.querySelector(".slot-name").textContent, "Claude Code");
  const reference = document.querySelector('#squadGrid [data-slot="3"]');
  for (const selector of [".slot-name", ".agent-state", ".slot-role", "[data-focus-slot]", ".slot-more-summary"]) {
    assert.ok(card.querySelector(selector) && reference.querySelector(selector), selector);
  }
  // Reference sheet.
  reference.querySelector("[data-focus-slot]").click();
  const referenceFields = sheetFields(document);
  assert.deepEqual(referenceFields, ["provider", "model", "capabilities", "status", "write", "network", "terminal"]);

  // Keyboard: the Detalle control is a native button reachable with focus.
  const detail = card.querySelector("[data-focus-slot]");
  document.querySelector('[data-view="squad"]').click();
  const claudeDetail = document.querySelector('#squadGrid [data-slot="8"] [data-focus-slot]');
  assert.equal(claudeDetail.tagName, "BUTTON");
  assert.equal(claudeDetail.type, "button");
  claudeDetail.focus();
  assert.equal(document.activeElement, claudeDetail);
  claudeDetail.click();
  assert.ok(detail);
  assert.equal(document.body.dataset.view, "focus");
  const pane = document.querySelector("#focusSplitContainer .focus-pane");
  assert.equal(pane.querySelector(".slot-name").textContent, "Claude Code");
  assert.match(pane.textContent, /UNIT-08/);
  assert.deepEqual(sheetFields(document), referenceFields);
  const claude = state.external_units.find(u => u.id === 8);
  const a = claude.access;
  assert.deepEqual(accessText(document), {
    write: expected(a.write, a.per_mission), network: expected(a.network, a.per_mission), terminal: expected(a.terminal, false),
  });
  assert.equal(document.querySelector('#focusSplitContainer [data-fact="provider"] dd').textContent, claude.provider);
  assert.equal(document.querySelector('#focusSplitContainer [data-fact="capabilities"] dd').textContent, claude.specialty);
  for (const list of document.querySelectorAll("#focusSplitContainer dl.unit-access")) assert.ok(list.getAttribute("aria-label"));
  const tab = document.querySelector('#focusSlotTabs [data-switch-focus="8"]');
  assert.equal(tab.getAttribute("aria-pressed"), "true");
  // Status refresh uses the real Claude endpoint; no slot endpoint for id 8.
  await new Promise(resolve => window.setTimeout(resolve, 20));
  assert.ok(requests.includes("/api/chat/claude/status"));
  assert.ok(!requests.some(url => String(url).startsWith("/api/slots/8")), requests.join(","));
  // Back to the squad restores keyboard focus to Claude's Detalle button.
  document.getElementById("focusBackGridBtn").click();
  assert.equal(document.activeElement, document.querySelector('#squadGrid [data-slot="8"] [data-focus-slot]'));
});

test("Claude comparte la barra de cuota y muestra ambos reinicios en la ficha", async t => {
  const {window, document} = loadPage(t, {available:true,primary_free:72,secondary_free:95,primary_resets_at:2000000000,secondary_resets_at:2000200000});
  document.querySelector('[data-view="squad"]').click();
  await new Promise(resolve => window.setTimeout(resolve, 25));
  const card = document.querySelector('#squadGrid [data-slot="8"]');
  assert.match(card.querySelector(".quota-inline").textContent,/5h 72%/);
  assert.match(card.querySelector(".quota-inline").textContent,/7d 95%/);
  assert.equal(card.querySelector(".quota-inline-fill").style.width,"72%");
  card.querySelector("[data-focus-slot]").click();
  const info=document.querySelector(".claude-quota").textContent;
  assert.match(info,/5 horas · 72% libre/);
  assert.match(info,/7 días · 95% libre/);
  assert.equal(info.match(/Reinicio/g).length,2);
});

test("El menú y el contador incluyen a Claude en todas las vistas", async t => {
  const {window, document} = loadPage(t);
  await new Promise(resolve => window.setTimeout(resolve, 25));
  const ids = [...state.slots, ...state.external_units].map(unit => String(unit.id));
  const count = document.getElementById("statAuth").textContent;
  assert.equal(count.split("/")[1], String(ids.length));
  for (const view of ["chat", "squad", "missions", "docs", "supervisor", "chat"]) {
    document.querySelector(`.nav-btn[data-view="${view}"]`).click();
    assert.equal(document.body.dataset.view, view);
    assert.equal(document.getElementById("statAuth").textContent, count);
    assert.deepEqual([...document.querySelectorAll("#miniRoster [data-jump-slot]")].map(b => b.dataset.jumpSlot), ids);
    for (const button of document.querySelectorAll("#mainRail [data-odyssey]"))
      assert.notEqual(window.getComputedStyle(button).display, "none");
  }
  document.getElementById("rosterToggle").click();
  document.querySelector('#miniRoster [data-jump-slot="8"]').click();
  assert.equal(document.body.dataset.view, "focus");
  assert.equal(document.querySelector('.nav-btn[aria-current="page"]').dataset.view, "squad");
  assert.equal(document.querySelector("#focusSplitContainer .slot-name").textContent, "Claude Code");
});
