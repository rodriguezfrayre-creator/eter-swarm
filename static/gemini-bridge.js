"use strict";
// Gemini bridge form. The server stores "" when api_key is missing, so an empty field
// may only be saved when there is no key to lose.
window.createGeminiBridge = function({state, api, showToast}) {
  const $ = id => document.getElementById(id);
  const input = $("geminiApiKeyInput"), model = $("geminiModelSelect"), save = $("saveGeminiKeyBtn");
  let modelEdited = false;
  const typedKey = () => input.value.trim();
  const configured = data => data?.antigravity_bridge?.gemini_api_configured;

  function refresh() {
    const known = configured(state.data);
    const saved = state.data?.config?.gemini_model;
    if (saved && !modelEdited) {
      if (![...model.options].some(option => option.value === saved)) model.add(new Option(saved, saved));
      model.value = saved;
    }
    save.disabled = !typedKey() && known !== false;
    $("geminiKeyHint").textContent = known === true
      ? "Ya hay una clave configurada; su valor no se muestra. Guardar con este campo vacío la borraría, así que para cambiar el modelo escribe también la clave."
      : known === false ? "No hay ninguna clave guardada. Puedes guardar solo el modelo."
      : "Comprobando si hay una clave guardada. Mientras tanto no se puede guardar con el campo vacío.";
  }

  async function submit() {
    const key = typedKey(), chosen = model.value;
    try {
      await api.guard("bridge", save, async () => {
        if (!key) {
          // This page may be out of date: another device could have stored a key.
          const fresh = await api("/api/state");
          if (state.data) state.data.antigravity_bridge = fresh.antigravity_bridge;
          if (configured(fresh) !== false) throw new Error("No se guardó: se borraría la clave configurada");
        }
        const result = await api("/api/supervisor/gemini-key", {
          method: "POST", body: JSON.stringify(key ? {api_key: key, model: chosen} : {model: chosen}),
        });
        if (result.model !== chosen || result.configured !== !!key)
          throw new Error("No se confirmó el cambio en Gemini. Comprueba el estado antes de repetir.");
        if (typedKey() === key) input.value = "";
        if (model.value === chosen) modelEdited = false;
        if (state.data) {
          state.data.config = {...state.data.config, gemini_model: result.model};
          state.data.antigravity_bridge = {...state.data.antigravity_bridge, gemini_api_configured: result.configured};
        }
      });
      showToast("Puente Antigravity actualizado");
    } catch (error) {
      showToast(error.message);
    } finally {
      refresh();
    }
  }

  input.addEventListener("input", refresh);
  model.addEventListener("change", () => { modelEdited = true; });
  save.addEventListener("click", submit);
  refresh();
  return {refresh};
};
