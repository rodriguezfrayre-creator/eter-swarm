"use strict";
// Theme overrides: saved values come from the server, drafts only hold the controls the user touched.
window.createThemeStudio = function({state, api, applyTheme, showToast}) {
  const $ = id => document.getElementById(id);
  const controls = {
    accent: {el: $("tsAccent"), css: "--accent"},
    accent2: {el: $("tsAccent2"), css: "--accent-2"},
    bgCanvas: {el: $("tsBgCanvas"), css: "--bg-canvas"},
    radiusPanel: {el: $("tsRadius"), css: "--radius-panel", label: $("tsRadiusVal")},
    scrimOpacity: {el: $("tsScrim"), css: "--scrim-opacity", label: $("tsScrimVal"), fallback: "0.46"},
  };
  const status = $("themeStatus"), discard = $("discardThemeBtn"), probe = document.createElement("i");
  const drafts = new Map();
  const isObject = value => !!value && typeof value === "object" && !Array.isArray(value);
  const saved = () => state.data?.config?.custom_theme;
  const loaded = () => isObject(saved());
  const effective = () => ({...(loaded() ? saved() : {}), ...Object.fromEntries(drafts)});

  // Color inputs only accept #rrggbb; imported themes may use any CSS color.
  function toHex(value) {
    if (/^#[0-9a-f]{6}$/i.test(value)) return value.toLowerCase();
    probe.style.color = "";
    probe.style.color = value;
    if (!probe.style.color) return "";
    document.body.append(probe);
    const parts = getComputedStyle(probe).color.match(/^rgba?\((\d+), (\d+), (\d+)/);
    probe.remove();
    return parts ? "#" + parts.slice(1).map(n => Number(n).toString(16).padStart(2, "0")).join("") : "";
  }

  function showValues() {
    const values = effective(), theme = getComputedStyle(document.documentElement);
    for (const [key, {el, css, label, fallback}] of Object.entries(controls)) {
      const raw = String(values[key] || theme.getPropertyValue(css).trim() || fallback || "");
      const value = el.type === "color" ? toHex(raw) : String(Number.parseFloat(raw));
      if (value && value !== "NaN") {
        if (el.value !== value) el.value = value;
        if (label) label.textContent = value;
      }
    }
  }

  function refresh() {
    const ready = loaded();
    if (state.data) applyTheme(state.data.config?.theme, state.data.eter_theme, effective());
    if (ready) showValues();
    Object.values(controls).forEach(({el}) => { el.disabled = !ready; });
    ["saveThemeStudioBtn", "resetThemeBtn", "exportThemeBtn"].forEach(id => { $(id).disabled = !ready; });
    discard.hidden = !drafts.size;
    status.textContent = ready ? (drafts.size ? "Hay cambios sin guardar." : "")
      : state.data ? "No se pudieron cargar los valores guardados. No se puede guardar para no sobrescribirlos."
      : "Cargando los valores guardados…";
  }

  // Preserve drafts on failure and block duplicate submissions of the same action.
  async function write(control, action, done) {
    let problem = "";
    try {
      await api.guard(["custom-theme",control], "#" + control, action);
      showToast(done);
    } catch (error) {
      problem = "No se guardó: " + error.message;
      showToast(problem);
    } finally {
      refresh();
      if (problem) status.textContent = problem;
    }
  }

  async function store(overrides) {
    const result = await api("/api/theme/custom", {method: "POST", body: JSON.stringify({overrides})});
    if (state.data) state.data.config = {...state.data.config, custom_theme: result.custom_theme};
  }

  for (const [key, {el}] of Object.entries(controls)) {
    el.addEventListener("input", () => { drafts.set(key, el.value); refresh(); });
  }
  $("saveThemeStudioBtn").addEventListener("click", () => {
    if (!loaded()) return;
    if (!drafts.size) return showToast("No hay cambios sin guardar");
    write("saveThemeStudioBtn", async () => {
      const sent = Object.fromEntries(drafts);
      // The server replaces the whole set, so merge over its current values.
      const current = (await api("/api/state")).config?.custom_theme;
      if (!isObject(current)) throw new Error("no se pudieron cargar los valores guardados");
      await store({...current, ...sent});
      Object.entries(sent).forEach(([key, value]) => { if (drafts.get(key) === value) drafts.delete(key); });
    }, "Overrides de tema guardados");
  });
  discard.addEventListener("click", () => { drafts.clear(); refresh(); $("saveThemeStudioBtn").focus(); });
  $("resetThemeBtn").addEventListener("click", () => {
    if (loaded()) write("resetThemeBtn", async () => { await store({}); drafts.clear(); }, "Preset restaurado");
  });
  $("exportThemeBtn").addEventListener("click", () => {
    if (!loaded()) return;
    const payload = JSON.stringify({baseTheme: state.data.config.theme || "sekai-eter", overrides: effective()}, null, 2);
    navigator.clipboard?.writeText(payload).catch(() => {});
    window.prompt("Tema JSON (ya copiado al portapapeles):", payload);
  });
  let importDraft = "";
  $("importThemeBtn").addEventListener("click", () => {
    const raw = window.prompt("Pega el JSON de tema exportado:", importDraft);
    if (!raw) return;
    importDraft = raw;
    let parsed;
    try { parsed = JSON.parse(raw); } catch { /* reported below */ }
    if (!isObject(parsed?.overrides)) return showToast("JSON inválido");
    write("importThemeBtn", async () => {
      if (parsed.baseTheme) await api("/api/settings", {method: "POST", body: JSON.stringify({theme: parsed.baseTheme})});
      await store(parsed.overrides);
      if (importDraft === raw) importDraft = "";
      drafts.clear();
    }, "Tema JSON importado");
  });
  refresh();
  return {refresh, effective};
};
