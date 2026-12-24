"use strict";
// Editor de la memoria compartida (documentos Markdown del proyecto).
// Extraído de app.js en la Fase 3 para separar la responsabilidad de edición
// de documentos del orquestador. El Cuaderno (notebook.js) reutiliza el mismo
// `state.activeDoc` y `state.data.docs`.
window.createMemoryEditor = function (ctx) {
  const { state, els, api, renderMarkdown, showToast, currentProject, updateSelection, renderProjectsAndDocs } = ctx;

  const drafts = new Map();
  const fileKey = () => JSON.stringify([state.data?.active_project?.id, state.activeDoc]);
  const docSearch = document.getElementById("docSearch");
  const docRead = document.getElementById("memoryRead");
  const editDoc = document.getElementById("toggleDocEditor");
  const saveDoc = document.getElementById("saveDocBtn");
  let editingFile = "", renderedFile, renderedText;
  const folded = text => text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

  function filterDocs() {
    const q = folded(docSearch.value.trim());
    let count = 0;
    document.querySelectorAll("#docTabs [data-doc]").forEach(button => {
      const file = button.dataset.doc;
      button.hidden = Boolean(q) && !folded(button.textContent + " " + file + " " + (state.data?.docs?.[file] || "")).includes(q);
      if (!button.hidden) count++;
    });
    document.getElementById("docEmpty").hidden = count !== 0;
  }

  function renderMemory() {
    const key = fileKey();
    const doc = drafts.get(key) ?? state.data?.docs?.[state.activeDoc] ?? "";
    const editing = editingFile === key;
    document.getElementById("memoryFile").textContent = state.activeDoc + (drafts.has(key) ? " · Borrador" : "");
    editDoc.textContent = editing ? "Vista previa" : "Editar";
    docRead.hidden = editing;
    els.docEditor.hidden = saveDoc.hidden = !editing;
    if (els.docEditor.value !== doc) els.docEditor.value = doc;
    if (!editing && (renderedFile !== key || renderedText !== doc)) {
      docRead.innerHTML = doc ? renderMarkdown(doc) : "<p>Documento vacío. Pulsa Editar para empezar.</p>";
      if (renderedFile !== key) docRead.scrollTop = 0;
      renderedFile = key;
      renderedText = doc;
    }
    filterDocs();
  }

  function memorySection(section) {
    updateSelection("[data-memory]", "memory", section);
    document.getElementById("memoryDocuments").hidden = section !== "documents";
    const resources = document.getElementById("memoryResources");
    resources.hidden = section === "documents";
    resources.dataset.section = section;
  }

  document.querySelectorAll("[data-memory]").forEach(b => b.onclick = () => memorySection(b.dataset.memory));
  docSearch.oninput = filterDocs;
  editDoc.onclick = () => {
    editingFile = editingFile === fileKey() ? "" : fileKey();
    renderMemory();
    if (editingFile) els.docEditor.focus();
  };
  els.docEditor.oninput = () => {
    drafts.set(fileKey(), els.docEditor.value);
    document.getElementById("memoryFile").textContent = state.activeDoc + " · Borrador";
  };
  document.querySelectorAll("#docTabs [data-doc]").forEach(b => {
    b.onclick = () => {
      state.activeDoc = b.dataset.doc;
      editingFile = drafts.has(fileKey()) ? fileKey() : "";
      document.querySelectorAll("#docTabs [data-doc]").forEach(button => {
        button.classList.toggle("is-selected", button === b);
        button.setAttribute("aria-pressed", String(button === b));
      });
      renderMemory();
    };
  });
  saveDoc.addEventListener("click", async () => {
    const doc_name = state.activeDoc, content = els.docEditor.value, key = fileKey();
    try {
      await api("/api/docs", {method: "POST", key: ["docs", key], body: JSON.stringify({doc_name, content})}, () => fileKey() === key && saveDoc);
      if (drafts.get(key) === content) drafts.delete(key);
      if (key === fileKey()) {
        (state.data.docs ??= {})[doc_name] = content;
        if (!drafts.has(key)) editingFile = "";
        renderMemory();
      }
      showToast(doc_name + " guardado");
    } catch (err) {
      showToast(err.message);
    }
  });

  els.injectContextToggle.addEventListener("change", api.handle(async () => {
    const pid = currentProject(), inject_context = els.injectContextToggle.checked;
    if (!pid) return;
    try {
      await api(`/api/projects/${pid}`, {method: "PATCH", body: JSON.stringify({inject_context})},
        () => currentProject() === pid && els.injectContextToggle);
      if (currentProject() === pid) state.data.active_project.inject_context = inject_context;
      showToast(inject_context ? "Memoria habilitada para el líder" : "Inyección de memoria pausada");
    } finally { renderProjectsAndDocs(); }
  }));

  return { renderMemory, memorySection, docSearch };
};
