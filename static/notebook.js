"use strict";
// Notebook (Cuaderno) — Fase 3 · Propuesta A.
// Panel lateral secundario con desplazamiento independiente y capacidad de
// contraerse. Por debajo de 1024px se convierte en un panel desplegable.
// Conserva el borrador, la posición de lectura y el contexto del chat.
window.createNotebook = function (ctx) {
  const { state, api, escapeHtml, showToast } = ctx;
  const renderMarkdown = ctx.renderMarkdown || window.markdownRender;

  const panel = document.getElementById("notebookPanel");
  const backdrop = document.getElementById("notebookBackdrop");
  const toggleBtn = document.getElementById("notebookToggle");
  if (!panel || !toggleBtn) return { open() {}, close() {}, toggle() {}, refresh() {} };
  if (!panel.querySelector("#notebookClose")) {
    panel.innerHTML =
      '<header class="notebook-head">' +
        '<div class="notebook-title"><h2 id="notebookTitle">Cuaderno</h2><span id="notebookDocName" class="notebook-docname"></span></div>' +
        '<button id="notebookClose" class="btn studio-icon-btn" type="button" aria-label="Cerrar cuaderno">' +
          '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>' +
        '</button>' +
      '</header>' +
      '<div class="notebook-tabs" id="notebookTabs" role="group" aria-label="Documentos del cuaderno"></div>' +
      '<div class="notebook-body" id="notebookBody">' +
        '<article id="notebookRead" class="notebook-read markdown-body" tabindex="0" aria-label="Lectura del documento"></article>' +
        '<textarea id="notebookEditor" class="field-textarea notebook-editor" aria-label="Editar documento" hidden rows="18"></textarea>' +
      '</div>' +
      '<footer class="notebook-foot">' +
        '<button id="notebookEdit" class="btn btn-sm" type="button">Editar</button>' +
        '<button id="notebookSave" class="btn btn-sm btn-primary" type="button" hidden>Guardar</button>' +
      '</footer>';
  }
  const closeBtn = document.getElementById("notebookClose");
  const readEl = document.getElementById("notebookRead");
  const editor = document.getElementById("notebookEditor");
  const editBtn = document.getElementById("notebookEdit");
  const saveBtn = document.getElementById("notebookSave");
  const tabsEl = document.getElementById("notebookTabs");
  const docNameEl = document.getElementById("notebookDocName");

  const DOCS = [
    ["CONTEXTO_ETER.md", "Contexto"],
    ["SPEC.md", "Especificación"],
    ["ARCHITECTURE.md", "Arquitectura"],
    ["DECISIONS.md", "Decisiones"],
    ["KNOWLEDGE.md", "Conocimiento"],
  ];
  const LABEL = Object.fromEntries(DOCS);

  const drafts = new Map();          // fileKey -> texto borrador
  const positions = new Map();       // fileKey -> scrollTop de lectura
  let editing = false;
  let renderedKey = "";
  let renderedText = "";
  let opener = null;

  const mq = window.matchMedia ? window.matchMedia("(max-width: 1023px)") : { matches: false, addEventListener() {} };
  const narrow = () => mq.matches;
  const fileKey = () => JSON.stringify([state.data?.active_project?.id, state.activeDoc]);

  function syncMode() {
    document.body.dataset.notebookMode = narrow() ? "drawer" : "dock";
  }

  function savePosition() {
    if (!readEl.hidden) positions.set(fileKey(), readEl.scrollTop);
  }

  function saveDraft() {
    if (editing && editor.value.trim()) drafts.set(fileKey(), editor.value);
    else if (editing) drafts.delete(fileKey());
  }

  function renderTabs() {
    tabsEl.innerHTML = DOCS.map(([file, label]) => {
      const selected = file === state.activeDoc;
      return `<button type="button" class="notebook-tab" data-nb-doc="${escapeHtml(file)}"
        aria-pressed="${selected}">${escapeHtml(label)}</button>`;
    }).join("");
    tabsEl.querySelectorAll("[data-nb-doc]").forEach(button => {
      button.addEventListener("click", () => {
        saveDraft();
        savePosition();
        state.activeDoc = button.dataset.nbDoc;
        editing = drafts.has(fileKey());
        renderTabs();
        renderDoc();
      });
    });
  }

  function renderDoc() {
    if (!state.data) return;
    const key = fileKey();
    const doc = drafts.get(key) ?? state.data.docs?.[state.activeDoc] ?? "";
    docNameEl.textContent = LABEL[state.activeDoc] || state.activeDoc;
    if (drafts.has(key)) docNameEl.textContent += " · Borrador";
    editBtn.textContent = editing ? "Vista previa" : "Editar";
    readEl.hidden = editing;
    editor.hidden = saveBtn.hidden = !editing;
    if (editor.value !== doc) editor.value = doc;
    if (!editing) {
      if (renderedKey !== key || renderedText !== doc) {
        readEl.innerHTML = doc ? renderMarkdown(doc) : "<p class=\"quiet-meta\">Documento vacío. Pulsa Editar para empezar.</p>";
        renderedKey = key;
        renderedText = doc;
      }
      const saved = positions.get(key);
      if (typeof saved === "number") readEl.scrollTop = saved;
      else readEl.scrollTop = 0;
    } else {
      editor.focus();
    }
  }

  function refresh() {
    if (!state.data || panel.hidden) return;
    renderTabs();
    renderDoc();
  }

  function setOpen(open, restoreFocus = true) {
    panel.hidden = !open;
    backdrop.hidden = narrow() ? !open : true;
    toggleBtn.setAttribute("aria-expanded", String(open));
    document.body.dataset.notebook = open ? "open" : "closed";
    if (open) {
      opener = document.activeElement;
      renderTabs();
      renderDoc();
      (closeBtn || readEl)?.focus({ preventScroll: true });
    } else {
      saveDraft();
      savePosition();
      editing = false;
      if (restoreFocus) (opener || toggleBtn)?.focus();
    }
  }

  function open() { setOpen(true); }
  function close(restoreFocus = true) { setOpen(false, restoreFocus); }
  function toggle() { setOpen(panel.hidden); }

  function trapTab(event) {
    if (event.key !== "Tab") return;
    const controls = [...panel.querySelectorAll("button:not(:disabled), select:not(:disabled), textarea:not(:disabled)")]
      .filter(control => control.getClientRects().length);
    if (!controls.length) return;
    const first = controls[0], last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  }

  toggleBtn.addEventListener("click", toggle);
  closeBtn?.addEventListener("click", () => close());
  backdrop?.addEventListener("click", () => close());
  editBtn?.addEventListener("click", () => {
    editing = !editing;
    renderDoc();
  });
  editor?.addEventListener("input", () => {
    drafts.set(fileKey(), editor.value);
    docNameEl.textContent = (LABEL[state.activeDoc] || state.activeDoc) + " · Borrador";
  });
  saveBtn?.addEventListener("click", async () => {
    const doc_name = state.activeDoc, content = editor.value, key = fileKey();
    try {
      await api("/api/docs", { method: "POST", key: ["docs", key], body: JSON.stringify({ doc_name, content }) },
        () => fileKey() === key && saveBtn);
      if (drafts.get(key) === content) drafts.delete(key);
      (state.data.docs ??= {})[doc_name] = content;
      if (!drafts.has(key)) editing = false;
      renderDoc();
      showToast(doc_name + " guardado");
    } catch (err) {
      showToast(err.message);
    }
  });
  panel?.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.hidden) {
      event.preventDefault();
      close();
    } else if (narrow() && !panel.hidden) {
      trapTab(event);
    }
  });
  mq?.addEventListener?.("change", () => {
    syncMode();
    if (!narrow() && backdrop && !backdrop.hidden) backdrop.hidden = true;
  });

  syncMode();
  return { open, close, toggle, refresh };
};
