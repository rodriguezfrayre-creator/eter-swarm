"use strict";
// Studio and unit names. Unsaved text lives in drafts, not in the DOM, so state updates cannot erase it.
window.createIdentity = function({state, api, escapeHtml, showToast, squadUnits, accountInfo}) {
  const $ = id => document.getElementById(id);
  const grid = $("identityUnitsGrid"), brandStatus = $("brandingStatus"), discardBrand = $("discardBrandingBtn");
  const brandInputs = {
    app_name: {el: $("brandAppName"), initial: ".eter Swarm"},
    app_subtitle: {el: $("brandAppSub"), initial: "Supervisor · 5 Cloud + 1 Local"},
    user_name: {el: $("brandUserName"), initial: "Eter"},
    supervisor_name: {el: $("brandSupName"), initial: "Antigravity"},
    supervisor_handle: {el: $("brandSupHandle"), initial: "antigravity"},
  };
  const unitFields = {name: "Nombre", handle: "Alias", role: "Rol"};
  // Each form (studio or one unit) has its drafts, last error and pending save.
  const forms = new Map();
  function form(id) {
    if (!forms.has(id)) forms.set(id, {drafts: new Map(), error: "", saving: false});
    return forms.get(id);
  }
  const statusText = ({drafts, error}) => !drafts.size ? "" : error ? "No se guardó: " + error : "Sin guardar";
  const brandValue = key => state.data?.config?.branding?.[key] || brandInputs[key].initial;
  const unit = id => squadUnits().find(s => s.id === id);
  const unitValue = (s, field) => field === "handle" ? "@" + (s.handle || `unit${s.id}`) : s[field] || "";

  function edit(id, field, value, savedValue) {
    const f = form(id);
    if (value === savedValue && !f.saving) f.drafts.delete(field);
    else f.drafts.set(field, value);
    f.error = "";
  }

  // `send` receives the drafts and must resolve only once the server has stored them.
  async function save(id, send, done, show) {
    const f = form(id);
    if (f.saving) return;
    if (!f.drafts.size) return showToast("No hay cambios sin guardar");
    const sent = new Map(f.drafts);
    f.saving = true;
    f.error = "";
    try {
      await api.guard(["identity", id], id === "brand" ? "#saveBrandingBtn" : api.byData("save-identity", id),
        () => send(Object.fromEntries(sent)));
      sent.forEach((value, field) => { if (f.drafts.get(field) === value) f.drafts.delete(field); });
      showToast(done);
    } catch (error) {
      f.error = error.message;
      showToast(error.message);
    } finally {
      f.saving = false;
      show(true);
    }
  }

  function showBrand(force = false) {
    const f = form("brand");
    for (const [key, {el}] of Object.entries(brandInputs)) {
      const value = f.drafts.get(key) ?? brandValue(key);
      if ((force || document.activeElement !== el) && el.value !== value) el.value = value;
    }
    brandStatus.textContent = statusText(f);
    discardBrand.hidden = !f.drafts.size;
  }

  function rowHtml(s) {
    const code = escapeHtml(s.code), f = form(s.id);
    const inputs = Object.entries(unitFields).map(([field, label]) =>
      `<input class="field-input${field === "handle" ? " mono-num" : ""}" type="text" data-id-${field}="${s.id}" value="${
        escapeHtml(f.drafts.get(field) ?? unitValue(s, field))}" placeholder="${field === "handle" ? "@alias" : label}" aria-label="${label} de ${code}">`);
    return `<div class="identity-unit-row" data-identity-row="${s.id}">
      <strong class="mono-num">${code}</strong>${inputs.join("")}
      <div class="identity-row-actions">
        <button class="btn btn-sm" type="button" data-save-identity="${s.id}" aria-label="Guardar ${code}">Guardar</button>
        <button class="btn btn-sm btn-ghost" type="button" data-discard-identity="${s.id}" aria-label="Descartar cambios de ${code}"${
          f.drafts.size ? "" : " hidden"}>Descartar</button>
      </div>
      <p class="form-status" role="status">${escapeHtml(statusText(f))}</p>${accountInfo(s)}
    </div>`;
  }

  // Updates one row in place, so focus and the other rows are left alone.
  function showRow(id) {
    const row = grid.querySelector(`[data-identity-row="${id}"]`), s = unit(id), f = form(id);
    if (!row || !s) return;
    for (const field of Object.keys(unitFields)) {
      const el = row.querySelector(`[data-id-${field}]`), value = f.drafts.get(field) ?? unitValue(s, field);
      if (el.value !== value) el.value = value;
    }
    row.querySelector(".form-status").textContent = statusText(f);
    row.querySelector("[data-discard-identity]").hidden = !f.drafts.size;
  }

  function render() {
    if (!state.data) return;
    $("brandTitle").textContent = brandValue("app_name");
    $("brandSub").textContent = brandValue("app_subtitle");
    document.title = `${brandValue("app_name")} — Mission Control`;
    showBrand();
    if (state.view === "supervisor" && state.settingsSubtab === "identity" && !grid.contains(document.activeElement)) {
      grid.innerHTML = squadUnits().map(rowHtml).join("");
    }
  }

  function saveUnit(id) {
    const s = unit(id);
    if (!s) return;
    const url = id === 8 ? "/api/branding/claude" : id >= 9 ? `/api/agents/${id}` : `/api/slots/${id}`;
    save(id, async drafts => {
      const body = Object.fromEntries(Object.keys(unitFields).map(field =>
        [field, (drafts[field] ?? unitValue(s, field)).trim()]));
      const {slot} = await api(url, {method: "PATCH", body: JSON.stringify(body)});
      const current = unit(id);
      if (current) Object.keys(unitFields).forEach(field => { current[field] = slot[field]; });
    }, `Identidad de ${s.code} actualizada`, () => showRow(id));
  }

  for (const [key, {el}] of Object.entries(brandInputs)) {
    el.addEventListener("input", () => { edit("brand", key, el.value, brandValue(key)); showBrand(); });
  }
  $("saveBrandingBtn").addEventListener("click", () => save("brand", async drafts => {
    const body = Object.fromEntries(Object.entries(drafts).map(([key, value]) => [key, value.trim()]));
    const {branding} = await api("/api/branding", {method: "POST", body: JSON.stringify(body)});
    state.data.config = {...state.data.config, branding};
  }, "Identidad y nombres guardados", showBrand));
  discardBrand.addEventListener("click", () => {
    forms.delete("brand");
    showBrand(true);
    brandInputs.app_name.el.focus();
  });
  grid.addEventListener("input", event => {
    const id = Number(event.target.closest("[data-identity-row]")?.dataset.identityRow);
    const field = Object.keys(unitFields).find(name => event.target.matches(`[data-id-${name}]`));
    if (!field || !unit(id)) return;
    edit(id, field, event.target.value, unitValue(unit(id), field));
    showRow(id);
  });
  grid.addEventListener("click", event => {
    const {saveIdentity, discardIdentity} = event.target.closest("button")?.dataset || {};
    if (saveIdentity) saveUnit(Number(saveIdentity));
    if (discardIdentity) {
      const id = Number(discardIdentity);
      form(id).drafts.clear();
      showRow(id);
      grid.querySelector(`[data-id-name="${id}"]`).focus();
    }
  });
  return {render};
};
