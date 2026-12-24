"use strict";
// Usage: node tests/contrast-browser.cjs [screenshot directory]. No real server or data involved.
const assert = require("node:assert/strict");
const path = require("node:path");
const {chromium, fixture, open, push, openAgent, openThemes} = require("./contrast-page.cjs");
const audit = require("./contrast-audit.cjs");
const shots = process.argv[2];
const EXTREMES = {
  iguales:{accent:"#777777", accent2:"#787878", bgCanvas:"#777777"},
  claros:{accent:"#fffffe", accent2:"#fffff0", bgCanvas:"#ffffff"},
  oscuros:{accent:"#010101", accent2:"#000000", bgCanvas:"#000000"},
  importados:{accent:"hsl(60 100% 50%)", accent2:"rgb(255 255 0 / 40%)", bgCanvas:"#ffff0080"},
};
const STATES = [
  ["IDLE", {}, "En espera"], ["WAITING_APPROVAL", {}, "Pendiente de aprobación · 0/1"],
  ["COMPLETED", {}, "Finalizado · 1/1"], ["COMPLETED", {error:"Ensayo"}, "Última misión · Revisar"],
  ["EXECUTING", {busy:true}, "En ejecución · 0/1"],
];

async function readable(page, scope, where) {
  const rows = await page.evaluate(audit, scope);
  assert.ok(rows.length, "Sin elementos: " + where);
  const bad = rows.filter(row => !row.ok);
  assert.deepEqual(bad, [], where);
}
const fits = page => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
const shot = (page, name, width) => shots && page.screenshot({path:path.join(shots, `${name}-${width}.png`)});

async function touch(page, scope) {
  const small = await page.evaluate(selector => [...document.querySelectorAll(selector)].map(el => {
    const box = el.getBoundingClientRect();
    return [el.id || el.textContent.trim(), box.width, box.height];
  }).filter(([,w,h]) => w && h && (w < 44 || h < 44)), scope);
  assert.deepEqual(small, []);
}

async function forms(browser, width, {theme, custom = {}, colorScheme, label}) {
  const where = [width, theme, colorScheme, label].join(" ");
  const page = await open(browser, {width, colorScheme, state:fixture({theme, custom, flow:"WAITING_APPROVAL"})});
  await readable(page, "#chatStage", where + " estado");
  await openAgent(page);
  await readable(page, "#accountDialog", where + " agente");
  await touch(page, "#accountForm :is(button, select, input:not([type=checkbox]), .agent-missions)");
  await page.hover("#accountSave");
  await readable(page, "#accountDialog footer", where + " botón con puntero");
  await page.mouse.move(0, 0);
  assert.ok(await fits(page), where);
  if (label === "tema") await shot(page, "agregar-agente" + (theme === "sekai-eter" ? "" : "-liquid-glass"), width);
  await page.evaluate(() => document.getElementById("accountDialog").close());
  await openThemes(page);
  await readable(page, "#subtab-settings-themes, #settingsBack", where + " temas");
  await touch(page, "#subtab-settings-themes :is(button, select, input)");
  assert.ok(await fits(page), where);
  if (theme === "sekai-eter" && ["tema", "iguales"].includes(label)) await shot(page, label === "tema" ? "ajustes-tema" : "ajustes-colores-extremos", width);
  for (const tab of ["identity", "bridge"]) {
    await page.click("#settingsBack");
    await page.click(`#settingsMenu [data-settings-subtab="${tab}"]`);
    await readable(page, "#subtab-settings-" + tab, where + " " + tab);
  }
  assert.deepEqual(page.writes, [], where + ": mostrar la interfaz no debe guardar nada");
  assert.deepEqual(page.errors, []);
  await page.close();
}

async function keepsUserValues(browser, width) {
  const saved = {...EXTREMES.iguales, radiusPanel:"9"};
  const page = await open(browser, {width, state:fixture({custom:saved})});
  await openThemes(page);
  const shown = () => page.evaluate(() => ["tsAccent","tsAccent2","tsBgCanvas"].map(id => document.getElementById(id).value));
  assert.deepEqual(await shown(), [saved.accent, saved.accent2, saved.bgCanvas]);
  const vars = await page.evaluate(() => ["--accent","--accent-2","--bg-canvas"].map(k => document.documentElement.style.getPropertyValue(k)));
  assert.deepEqual(vars, [saved.accent, saved.accent2, saved.bgCanvas]);
  await page.fill("#tsAccent", "#767676");
  await readable(page, "#subtab-settings-themes", "vista previa");
  await page.click("#saveThemeStudioBtn");
  await page.waitForFunction(() => document.getElementById("discardThemeBtn").hidden);
  assert.deepEqual(page.writes, [{pathname:"/api/theme/custom", body:{overrides:{...saved, accent:"#767676"}}}]);
  assert.deepEqual(await shown(), ["#767676", saved.accent2, saved.bgCanvas]);
  await push(page, fixture());
  const inline = await page.evaluate(() => document.documentElement.style.getPropertyValue("--ui-surface"));
  assert.equal(inline, "#fff7f2", "Al quitar los colores vuelve la crema del tema");
  await page.close();
}

async function missionStatus(browser, width, height) {
  const page = await open(browser, {width, state:fixture()});
  await page.setViewportSize({width, height});
  for (const [flow, extra, text] of STATES) {
    await push(page, fixture({flow, extra}));
    const view = await page.evaluate(() => {
      const el = document.getElementById("chatStage"), box = el.getBoundingClientRect();
      const hits = [...el.parentElement.children, document.getElementById("chatFeed"), document.querySelector(".work-tabs")]
        .filter(other => other !== el).filter(other => {
          const r = other.getBoundingClientRect();
          return r.width && r.height && r.left < box.right - .5 && r.right > box.left + .5 && r.top < box.bottom - .5 && r.bottom > box.top + .5;
        }).map(other => other.id || other.className);
      const top = document.elementFromPoint((box.left + box.right) / 2, (box.top + box.bottom) / 2);
      return {text:el.innerText, hits, onTop:top === el, inside:box.width > 0 && box.left >= 0 && box.right <= innerWidth && box.top >= 0,
        clipped:el.scrollWidth > el.clientWidth + 1, shown:getComputedStyle(el).display !== "none"};
    });
    assert.deepEqual(view, {text, hits:[], onTop:true, inside:true, clipped:false, shown:true}, `${width}x${height} ${flow}`);
    await readable(page, "#chatStage", `${width} ${flow}`);
    assert.ok(await fits(page));
    if (height === 850 && !extra.error && !extra.busy) {
      await shot(page, {IDLE:"estado-en-espera", WAITING_APPROVAL:"estado-pendiente", COMPLETED:"estado-finalizado"}[flow], width);
    }
  }
  assert.deepEqual(page.errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [390, 1366]) {
      for (const theme of ["sekai-eter","ios-liquid-glass","sekaipop-zzz","astral-hsr","new-eridu","eter-sync"])
        await forms(browser, width, {theme, colorScheme:"light", label:"tema"});
      await forms(browser, width, {theme:"sekai-eter", colorScheme:"dark", label:"sistema oscuro"});
      for (const [label, custom] of Object.entries(EXTREMES)) for (const theme of ["sekai-eter", "sekaipop-zzz"])
        await forms(browser, width, {theme, custom, colorScheme:"light", label});
      await keepsUserValues(browser, width);
      await missionStatus(browser, width, 850);
      console.log("OK", width, "px · contraste, colores extremos, valores guardados y estado");
    }
    await missionStatus(browser, 390, 430);
    console.log("OK 390x430 · estado con el teclado abierto");
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
