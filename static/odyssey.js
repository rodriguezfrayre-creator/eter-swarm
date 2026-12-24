/* Odisea — panel móvil compacto (OpenCode Go) para hilos, memoria y skills,
   biblioteca, galería, capturas/navegador, investigación y tareas.
   El integrador carga este archivo junto a odyssey.css y llama una sola vez a
   window.createOdyssey({ api, state, showToast, switchView }).
   Devuelve la instancia { open, close }. Las respuestas antiguas se anulan al
   cambiar de proyecto o al cerrar/reabrir el panel. */
(() => {
  "use strict";

  const KIND_LABEL = { note: "Nota", memory: "Recuerdo", skill: "Skill", report: "Reporte" };
  const KIND_PLURAL = { note: "Notas", memory: "Recuerdos", skill: "Skills", report: "Reportes" };
  const KIND_LIST = ["note", "memory", "skill", "report"];
  const SCHEDULE_KIND = { reminder: "Recordatorio", status: "Informe de estado" };
  const REPEAT_LABEL = { once: "Una vez", daily: "Diaria", weekly: "Semanal" };
  function defaultChatTitle() {
    const d = new Date();
    return `Chat ${d.toLocaleDateString("es-MX")} ${d.toLocaleTimeString("es-MX", { hour12: false })}`;
  }

  window.createOdyssey = function ({ api, state, showToast, switchView }) {
    const pid = () =>
      (state && state.data && state.data.active_project && state.data.active_project.id) || null;

    let generation = 0;
    let overviewVersion = 0;
    let editing = "";
    let overview = null;
    let researchResult = null;
    let libraryKind = "";
    let libraryQuery = "";
    let threadsQuery = "";
    let galleryItem = null; // null = lista; {id,title} = ampliada

    // ---------- helpers ----------
    function el(tag, attrs, ...children) {
      const n = document.createElement(tag);
      if (attrs) {
        for (const k of Object.keys(attrs)) {
          const v = attrs[k];
          if (v == null) continue;
          if (k === "class") n.className = v;
          else if (k === "text") n.textContent = v;
          else n.setAttribute(k, v);
        }
      }
      for (const c of children) if (c != null) n.append(c);
      return n;
    }
    function icon(name) {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("class", "icon");
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("aria-hidden", "true");
      const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
      use.setAttribute("href", "#wi-" + name);
      svg.append(use);
      return svg;
    }
    const fmtTime = (ts) => {
      const n = Number(ts);
      if (!Number.isFinite(n)) return "—";
      return new Date(n * 1000).toLocaleString("es-MX", {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      });
    };
    const pad2 = (n) => String(n).padStart(2, "0");
    const localValue = (d) =>
      `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;

    // ---------- diálogo único ----------
    const dialog = el("dialog", { class: "work-sheet odyssey-sheet", "aria-label": "Odisea" });

    const closeBtn = el("button", {
      type: "button",
      "data-dismiss": "true",
      "aria-label": "Cerrar Odisea",
      title: "Cerrar",
    });
    closeBtn.append(icon("cross"));
    const header = el("header", {}, el("h2", {}, "Hilos y herramientas"), closeBtn);

    const tabs = el("nav", { class: "ody-tabs", role: "tablist", "aria-label": "Secciones de Odisea" });
    const SECTIONS = [
      ["threads", "Hilos"],
      ["library", "Biblioteca"],
      ["tasks", "Tareas"],
      ["gallery", "Galería"],
      ["research", "Investigar"],
    ];
    const tabBtn = {};
    const panel = {};
    const tabCount = {};
    for (const [key, label] of SECTIONS) {
      const count = el("b", { class: "ody-tab-count", "aria-hidden": "true" });
      const btn = el(
        "button",
        {
          type: "button",
          role: "tab",
          class: "ody-tab",
          "aria-controls": "ody-panel-" + key,
          "aria-selected": "false",
        },
        el("span", {}, label),
        count,
      );
      btn.dataset.section = key;
      btn.addEventListener("click", () => showSection(key));
      tabs.append(btn);
      tabBtn[key] = btn;
      tabCount[key] = count;
      panel[key] = el("section", {
        id: "ody-panel-" + key,
        role: "tabpanel",
        class: "ody-panel",
        "aria-label": label,
        hidden: "true",
      });
    }

    const statusEl = el("p", { class: "ody-status", role: "status", "aria-live": "polite" });
    const body = el("div", { class: "ody-body" }, statusEl, ...SECTIONS.map(([k]) => panel[k]));
    dialog.append(header, tabs, body);
    document.body.append(dialog);

    function setStatus(msg) {
      statusEl.textContent = msg || "";
    }

    // ---------- secciones: hilos ----------
    const threadsActive = el("div", { class: "ody-active" });
    const threadsTitle = el("input", {
      class: "ody-input",
      type: "text",
      placeholder: "Título opcional para chat nuevo",
      "aria-label": "Título opcional para chat nuevo",
      maxlength: "120",
    });
    const threadsNew = el("button", { class: "ody-btn ody-btn-primary", type: "button" }, "Nuevo");
    const threadsFork = el(
      "button",
      {
        class: "ody-btn",
        type: "button",
        title: "Bifurca el hilo activo copiando su historial de texto",
      },
      "Bifurcar",
    );
    const threadsFilter = el("input", {
      class: "ody-input",
      type: "search",
      placeholder: "Filtrar hilos…",
      "aria-label": "Filtrar hilos",
    });
    const threadsList = el("ul", { class: "ody-list" });

    threadsNew.addEventListener("click", () => doThread("new"));
    threadsFork.addEventListener("click", () => doThread("fork"));
    threadsFilter.addEventListener("input", () => {
      threadsQuery = threadsFilter.value.trim().toLowerCase();
      renderThreads();
    });

    panel.threads.append(
      el("div", { class: "ody-field" }, el("span", { class: "ody-label" }, "Hilo activo"), threadsActive),
      el("div", { class: "ody-row" }, threadsTitle, threadsNew),
      el(
        "div",
        { class: "ody-row" },
        threadsFork,
        el("span", { class: "ody-hint" }, "Bifurcar copia el historial de texto"),
      ),
      el(
        "div",
        { class: "ody-field" },
        el("span", { class: "ody-label" }, "Todos los hilos"),
        threadsFilter,
        threadsList,
      ),
    );

    // ---------- secciones: biblioteca ----------
    const libChips = el("div", { class: "ody-chips", role: "group", "aria-label": "Filtrar por tipo" });
    const libChipBtn = {};
    function makeChip(k, label) {
      const c = el("button", { class: "ody-chip", type: "button", "aria-pressed": "false" }, label);
      c.dataset.kind = k;
      c.addEventListener("click", () => setLibraryKind(k));
      libChipBtn[k] = c;
      libChips.append(c);
    }
    makeChip("", "Todas");
    for (const k of KIND_LIST) makeChip(k, KIND_PLURAL[k]);

    const libQuery = el("input", {
      class: "ody-input",
      type: "search",
      placeholder: "Buscar en biblioteca…",
      "aria-label": "Buscar en biblioteca",
    });
    const libKind = el("select", { class: "ody-select", "aria-label": "Tipo de entrada" });
    for (const k of KIND_LIST) libKind.append(el("option", { value: k }, KIND_LABEL[k]));
    const libTitle = el("input", {
      class: "ody-input",
      type: "text",
      placeholder: "Título",
      "aria-label": "Título de la entrada",
      maxlength: "160",
    });
    const libBody = el("textarea", {
      class: "ody-textarea",
      placeholder: "Contenido…",
      "aria-label": "Contenido de la entrada",
      rows: "3",
    });
    const libAdd = el("button", { class: "ody-btn ody-btn-primary", type: "button" }, "Guardar entrada");
    const resetEntry = el("button", { type: "button", class: "ody-btn", hidden: true }, "Cancelar edición");
    function resetEditor() {
      editing = "";
      libAdd.textContent = "Guardar entrada";
      resetEntry.hidden = true;
      libTitle.value = "";
      libBody.value = "";
    }
    resetEntry.onclick = resetEditor;
    const libDocs = el("button", { class: "ody-btn", type: "button" }, "Abrir documentos");
    const libList = el("ul", { class: "ody-list" });

    libQuery.addEventListener("input", () => {
      libraryQuery = libQuery.value.trim().toLowerCase();
      renderLibrary();
    });
    libAdd.addEventListener("click", addItem);
    libDocs.addEventListener("click", () => {
      if (typeof switchView === "function") switchView("docs");
      close();
    });

    panel.library.append(
      el("div", { class: "ody-field" }, el("span", { class: "ody-label" }, "Filtrar"), libChips, libQuery),
      el(
        "div",
        { class: "ody-field" },
        el("span", { class: "ody-label" }, "Nueva entrada"),
        libKind,
        libTitle,
        libBody,
        libAdd,
      ),
      el("div", { class: "ody-field" }, el("span", { class: "ody-label" }, "Entradas"), libList),
      el("div", { class: "ody-row" }, libDocs),
    );

    libAdd.after(resetEntry);
    // ---------- secciones: tareas ----------
    const taskTitle = el("input", {
      class: "ody-input",
      type: "text",
      placeholder: "Título de la tarea",
      "aria-label": "Título de la tarea",
      maxlength: "160",
    });
    const taskKind = el("select", { class: "ody-select", "aria-label": "Tipo de tarea" });
    taskKind.append(
      el("option", { value: "reminder" }, "Recordatorio"),
      el("option", { value: "status" }, "Informe de estado"),
    );
    const taskAt = el("input", { class: "ody-input", type: "datetime-local", "aria-label": "Fecha y hora" });
    const taskRepeat = el("select", { class: "ody-select", "aria-label": "Repetición" });
    taskRepeat.append(
      el("option", { value: "once" }, "Una vez"),
      el("option", { value: "daily" }, "Diaria"),
      el("option", { value: "weekly" }, "Semanal"),
    );
    const taskAdd = el("button", { class: "ody-btn ody-btn-primary", type: "button" }, "Programar");
    const taskList = el("ul", { class: "ody-list" });
    taskAt.value = localValue(new Date(Date.now() + 3600000));
    taskAdd.addEventListener("click", addSchedule);

    panel.tasks.append(
      el(
        "div",
        { class: "ody-field" },
        el("span", { class: "ody-label" }, "Nueva tarea"),
        taskTitle,
        taskKind,
        el("div", { class: "ody-row" }, taskAt, taskRepeat),
        taskAdd,
      ),
      el("div", { class: "ody-field" }, el("span", { class: "ody-label" }, "Programadas"), taskList),
    );

    // ---------- secciones: galería ----------
    const capDevice = el("select", { class: "ody-select", "aria-label": "Dispositivo" });
    capDevice.append(
      el("option", { value: "mobile" }, "Móvil"),
      el("option", { value: "desktop" }, "Escritorio"),
    );
    capDevice.value = innerWidth <= 760 ? "mobile" : "desktop";
    const capUrl = el("input", {
      class: "ody-input",
      type: "url",
      placeholder: "URL pública https:// (opcional)",
      "aria-label": "URL pública https",
    });
    const capBtn = el("button", { class: "ody-btn ody-btn-primary", type: "button" }, "Capturar");
    const capResult = el("div", { class: "ody-capture-result", hidden: "true" });
    const galleryGrid = el("div", { class: "ody-gallery" });
    const galleryDetail = el("div", { class: "ody-gallery-detail", hidden: "true" });
    capBtn.addEventListener("click", () => doCapture());

    panel.gallery.append(
      el(
        "div",
        { class: "ody-field" },
        el("span", { class: "ody-label" }, "Captura o navegador de solo lectura"),
        el("div", { class: "ody-row" }, capDevice, capUrl),
        capBtn,
        capResult,
      ),
      el(
        "div",
        { class: "ody-field" },
        el("span", { class: "ody-label" }, "Galería"),
        galleryGrid,
        galleryDetail,
      ),
    );

    // ---------- secciones: investigar ----------
    const resQuery = el("input", {
      class: "ody-input",
      type: "text",
      placeholder: "Tema a investigar…",
      "aria-label": "Tema a investigar",
    });
    const resBtn = el("button", { class: "ody-btn ody-btn-primary", type: "button" }, "Investigar");
    const resResult = el("div", { class: "ody-report", hidden: "true" });
    resBtn.addEventListener("click", doResearch);

    panel.research.append(
      el(
        "div",
        { class: "ody-field" },
        el("span", { class: "ody-label" }, "Investigación"),
        el("p", { class: "ody-hint" }, "Genera un informe con fuentes y lo guarda en Biblioteca."),
        el("div", { class: "ody-row" }, resQuery, resBtn),
        resResult,
      ),
    );

    // ---------- estado y render ----------
    function showSection(key) {
      for (const [k, btn] of Object.entries(tabBtn)) {
        const active = k === key;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", String(active));
      }
      for (const [k, p] of Object.entries(panel)) p.hidden = k !== key;
      body.scrollTop = 0;
    }

    function updateCounts() {
      tabCount.threads.textContent = (overview && overview.threads ? overview.threads.length : 0) || "";
      tabCount.library.textContent = (overview && overview.items ? overview.items.length : 0) || "";
      tabCount.tasks.textContent = (overview && overview.schedules ? overview.schedules.length : 0) || "";
      tabCount.gallery.textContent = (overview && overview.gallery ? overview.gallery.length : 0) || "";
      tabCount.research.textContent = "";
    }

    function render() {
      updateCounts();
      renderThreads();
      renderLibrary();
      renderTasks();
      renderGallery();
      renderResearch();
    }

    // ----- hilos -----
    async function doThread(action) {
      const title = threadsTitle.value.trim() || (action === "new" ? defaultChatTitle() : "");
      if (action !== "switch" && !title) {
        setStatus("Escribe un título para el hilo.");
        threadsTitle.focus();
        return;
      }
      const ok = await post("/api/odyssey/thread", { action, title }, true);
      if (ok) {
        threadsTitle.value = "";
        if (typeof showToast === "function")
          showToast(action === "fork" ? "Hilo bifurcado." : "Hilo creado.");
      }
    }
    async function doSwitch(id) {
      const ok = await post("/api/odyssey/thread", { action: "switch", title: "", thread_id: id }, true);
      if (ok && typeof showToast === "function") showToast("Hilo cambiado.");
    }
    function renderThreads() {
      const threads = (overview && overview.threads) || [];
      const active = (overview && overview.active) || "main";
      const activeThread = threads.find((t) => t.id === active);
      threadsActive.replaceChildren(
        el("strong", null, activeThread ? activeThread.title : "main"),
        el("small", null, (activeThread ? activeThread.count : 0) + " mensajes"),
      );
      threadsList.replaceChildren();
      const q = threadsQuery;
      const filtered = threads.filter(
        (t) =>
          !q ||
          String(t.title || "")
            .toLowerCase()
            .includes(q),
      );
      if (!filtered.length) {
        threadsList.append(el("li", { class: "ody-empty" }, q ? "Sin coincidencias." : "Sin hilos todavía."));
        return;
      }
      for (const t of filtered) {
        const isActive = t.id === active;
        const main = el("div", { class: "ody-item-main" });
        main.append(el("strong", null, t.title || "main"), el("small", null, t.count + " mensajes" + (t.updated_at == null ? "" : " · " + fmtTime(t.updated_at))));
        const btn = el(
          "button",
          { class: "ody-btn ody-btn-ghost", type: "button" },
          isActive ? "Activo" : "Abrir",
        );
        btn.disabled = isActive;
        btn.dataset.odyThread = t.id;
        if (!isActive) btn.addEventListener("click", () => doSwitch(t.id));
        threadsList.append(el("li", { class: "ody-item" + (isActive ? " is-active" : "") }, main, btn));
      }
    }

    // ----- biblioteca -----
    function setLibraryKind(k) {
      libraryKind = k;
      for (const [key, btn] of Object.entries(libChipBtn)) {
        const on = key === k;
        btn.classList.toggle("is-active", on);
        btn.setAttribute("aria-pressed", String(on));
      }
      renderLibrary();
    }
    async function addItem() {
      const title = libTitle.value.trim();
      if (!title) {
        setStatus("Escribe un título.");
        libTitle.focus();
        return;
      }
      const target = editing, content = libBody.value;
      const ok = await post("/api/odyssey/item", {
        id: editing,
        kind: libKind.value,
        title,
        body: libBody.value.trim(),
      });
      if (ok && target === editing && libTitle.value.trim() === title && libBody.value === content) {
        resetEditor();
      }
    }
    async function removeItem(id) {
      if (!confirm("¿Eliminar esta entrada de la biblioteca?")) return;
      await post("/api/odyssey/remove", { id });
    }
    function useSkill(item) {
      const input = document.getElementById("chatInput");
      if (!input) {
        setStatus("No se encontró el cuadro de chat.");
        return;
      }
      if (input.readOnly) return setStatus("El mensaje está pendiente.");
      input.value = [input.value.trim(), (item.body || item.title || "").trim()].filter(Boolean).join("\n");
      input.dispatchEvent(new Event("input", { bubbles: true }));
      close();
      input.focus();
    }
    function renderLibrary() {
      const items = (overview && overview.items) || [];
      libList.replaceChildren();
      const q = libraryQuery;
      const filtered = items.filter(
        (it) =>
          (!libraryKind || it.kind === libraryKind) &&
          (!q ||
            String(it.title + " " + (it.body || ""))
              .toLowerCase()
              .includes(q)),
      );
      if (!filtered.length) {
        libList.append(el("li", { class: "ody-empty" }, "Sin entradas."));
        return;
      }
      for (const it of filtered) {
        const head = el("div", { class: "ody-item-head" });
        head.append(
          el("strong", null, it.title),
          el("span", { class: "ody-badge" }, KIND_LABEL[it.kind] || it.kind),
        );
        const actions = el("div", { class: "ody-actions" });
        const edit = el("button", { class: "ody-btn", type: "button" }, "Editar");
        edit.onclick = () => {
          if ((libTitle.value || libBody.value) && !confirm("¿Reemplazar el borrador?")) return;
          editing = it.id;
          libKind.value = it.kind;
          libTitle.value = it.title;
          libBody.value = it.body;
          resetEntry.hidden = false;
          libAdd.textContent = "Guardar cambios";
          libTitle.focus();
        };
        actions.append(edit);
        if (it.kind === "skill") {
          const use = el("button", { class: "ody-btn ody-btn-ghost", type: "button" }, "Usar");
          use.addEventListener("click", () => useSkill(it));
          actions.append(use);
        }
        const del = el(
          "button",
          {
            class: "ody-btn ody-btn-ghost ody-btn-danger",
            type: "button",
            "aria-label": "Eliminar " + it.title,
          },
          "Borrar",
        );
        del.dataset.odyRemove = it.id;
        del.addEventListener("click", () => removeItem(it.id));
        actions.append(del);
        const li = el("li", { class: "ody-item ody-item-col" }, head);
        if (it.body) li.append(el("details", {}, el("summary", {}, "Leer contenido"), el("p", {}, it.body)));
        li.append(actions);
        libList.append(li);
      }
    }

    // ----- tareas -----
    async function addSchedule() {
      const title = taskTitle.value.trim();
      const atVal = taskAt.value;
      if (!title) {
        setStatus("Escribe un título.");
        taskTitle.focus();
        return;
      }
      if (!atVal) {
        setStatus("Elige fecha y hora.");
        taskAt.focus();
        return;
      }
      const at = Math.floor(new Date(atVal).getTime() / 1000);
      if (!Number.isFinite(at)) {
        setStatus("Fecha y hora inválidas.");
        return;
      }
      const ok = await post("/api/odyssey/schedule", {
        title,
        kind: taskKind.value,
        at,
        repeat: taskRepeat.value,
      });
      if (ok && taskTitle.value.trim() === title && taskAt.value === atVal) {
        taskTitle.value = "";
        taskAt.value = localValue(new Date(Date.now() + 3600000));
      }
    }
    async function unschedule(id) {
      if (!confirm("¿Quitar esta automatización?")) return;
      await post("/api/odyssey/unschedule", { id });
    }
    function renderTasks() {
      const schedules = (overview && overview.schedules) || [];
      taskList.replaceChildren();
      if (!schedules.length) {
        taskList.append(el("li", { class: "ody-empty" }, "Sin tareas programadas."));
        return;
      }
      for (const s of schedules) {
        const main = el("div", { class: "ody-item-main" });
        main.append(
          el("strong", null, s.title),
          el(
            "small",
            null,
            (SCHEDULE_KIND[s.kind] || s.kind) +
              " · " +
              (REPEAT_LABEL[s.repeat] || s.repeat) +
              " · " +
              fmtTime(s.at),
          ),
        );
        const del = el(
          "button",
          {
            class: "ody-btn ody-btn-ghost ody-btn-danger",
            type: "button",
            "aria-label": "Quitar " + s.title,
          },
          "Quitar",
        );
        del.dataset.odyUnschedule = s.id;
        del.addEventListener("click", () => unschedule(s.id));
        taskList.append(el("li", { class: "ody-item" }, main, del));
      }
    }

    // ----- galería -----
    function imageUrl(id) {
      return (
        "/api/odyssey/image/" + encodeURIComponent(id) + "?project_id=" + encodeURIComponent(pid() || "")
      );
    }
    function renderCapture(res) {
      capResult.hidden = false;
      capResult.replaceChildren();
      capResult.append(el("strong", { class: "ody-report-title" }, res.title || "Captura"));
      if (res.id)
        capResult.append(
          el(
            "a",
            { href: imageUrl(res.id), target: "_blank", rel: "noopener" },
            el("img", { src: imageUrl(res.id), alt: res.title || "Captura" }),
          ),
        );
      if (res.text) capResult.append(el("p", { class: "ody-capture-text" }, res.text));
      const links = Array.isArray(res.links) ? res.links : [];
      if (links.length) {
        const box = el("div", { class: "ody-links" });
        for (const l of links) {
          const b = el("button", { class: "ody-link-btn", type: "button" }, l.title || l.url || "");
          b.title = l.url || "";
          b.addEventListener("click", () => doCapture(l.url, b));
          box.append(b);
        }
        capResult.append(box);
      }
    }
    async function doCapture(urlOverride, control = capBtn) {
      const url = (urlOverride != null ? urlOverride : capUrl.value).trim();
      if (url && !/^https:\/\//i.test(url)) {
        setStatus("La URL debe ser pública y empezar por https://");
        return;
      }
      const p = pid();
      if (!p) {
        setStatus("Selecciona un proyecto.");
        return;
      }
      const gen = generation;
      setStatus("Capturando…");
      try {
        const res = await api("/api/odyssey/capture", {
          method: "POST",
          key:["capture",p,urlOverride || "form"], body:JSON.stringify({project_id:p,device:capDevice.value,url}),
        }, control);
        if (gen !== generation || pid() !== p) return;
        renderCapture(res);
        setStatus("");
        await refresh();
      } catch (err) {
        if (gen === generation)
          setStatus("Error: " + (err && err.message ? err.message : "Captura fallida."));
      }
    }
    function renderGalleryDetail(g) {
      galleryDetail.replaceChildren();
      const img = el("img", { class: "ody-detail-img", alt: g.title || "Captura" });
      img.src = imageUrl(g.id);
      const back = el("button", { class: "ody-btn", type: "button" }, "Volver");
      back.addEventListener("click", () => {
        galleryItem = null;
        renderGallery();
      });
      const dl = el(
        "a",
        {
          class: "ody-btn ody-btn-primary",
          href: imageUrl(g.id),
          download: (g.title || "captura") + ".png",
          rel: "noopener",
        },
        "Descargar",
      );
      const del = el("button", { class: "ody-btn ody-btn-danger", type: "button" }, "Eliminar");
      del.dataset.odyDeleteImage = g.id;
      del.addEventListener("click", async () => {
        if (confirm("¿Eliminar esta captura?") && await post("/api/odyssey/delete-image", {id:g.id}) && galleryItem?.id === g.id) {
          galleryItem = null;
          renderGallery();
        }
      });
      galleryDetail.append(
        el("strong", { class: "ody-report-title" }, g.title || ""),
        img,
        el("div", { class: "ody-row" }, back, dl, del),
      );
    }
    function renderGallery() {
      const gallery = (overview && overview.gallery) || [];
      if (galleryItem) {
        galleryGrid.hidden = true;
        galleryDetail.hidden = false;
        renderGalleryDetail(galleryItem);
        return;
      }
      galleryDetail.hidden = true;
      galleryGrid.hidden = false;
      galleryGrid.replaceChildren();
      if (!gallery.length) {
        galleryGrid.append(el("p", { class: "ody-empty" }, "Sin capturas guardadas."));
        return;
      }
      for (const g of gallery) {
        const img = el("img", { alt: g.title || "Captura", loading: "lazy" });
        img.src = imageUrl(g.id);
        const card = el("button", { class: "ody-shot", type: "button" });
        card.append(img, el("div", { class: "ody-shot-caption" }, g.title || ""));
        card.addEventListener("click", () => {
          galleryItem = g;
          renderGallery();
        });
        galleryGrid.append(card);
      }
    }

    // ----- investigar -----
    async function doResearch() {
      const query = resQuery.value.trim();
      if (!query) {
        setStatus("Escribe un tema.");
        resQuery.focus();
        return;
      }
      const p = pid();
      if (!p) {
        setStatus("Selecciona un proyecto.");
        return;
      }
      const gen = generation;
      setStatus("Investigando…");
      try {
        const res = await api("/api/odyssey/research", {
          method: "POST",
          key:["research",p], body:JSON.stringify({project_id:p,query}),
        }, resBtn);
        if (gen !== generation || pid() !== p) return;
        researchResult = res;
        renderResearch();
        setStatus("");
        await refresh();
      } catch (err) {
        if (gen === generation)
          setStatus("Error: " + (err && err.message ? err.message : "Investigación fallida."));
      }
    }
    function renderResearch() {
      if (!researchResult) {
        resResult.hidden = true;
        return;
      }
      resResult.hidden = false;
      resResult.replaceChildren(
        el("strong", { class: "ody-report-title" }, researchResult.title || "Informe"),
        el("p", { class: "ody-report-body" }, researchResult.body || ""),
        el("small", { class: "ody-hint" }, "Informe guardado en Biblioteca."),
      );
    }

    // ---------- red ----------
    async function refresh(control) {
      const p = pid(), version = ++overviewVersion;
      const gen = generation;
      try {
        const data = await api("/api/odyssey/overview?project_id=" + encodeURIComponent(p), {}, control);
        if (version !== overviewVersion || gen !== generation || pid() !== p) return false;
        overview = data;
        render();
        return true;
      } catch (err) {
        if (gen === generation)
          setStatus("No se pudo actualizar: " + (err && err.message ? err.message : ""));
        return false;
      }
    }
    async function loadOverview() {
      const p = pid();
      if (!p) {
        setStatus("Selecciona un proyecto.");
        render();
        return;
      }
      setStatus("Cargando…");
      const ok = await refresh("#openOdyssey");
      if (ok) setStatus("");
    }
    async function post(path, payload, closeOnSuccess) {
      const p = pid();
      if (!p) {
        setStatus("Selecciona un proyecto primero.");
        return false;
      }
      const gen = generation, route = path.split("/").pop(), {action, thread_id, id} = payload;
      const key = action ? ["thread",p,action,...(thread_id ? [thread_id] : [])] : [route,p,id || "new"];
      const control = {
        thread:action === "switch" ? api.byData("ody-thread",thread_id) : action === "fork" ? threadsFork : threadsNew,
        item:() => editing === id && libAdd, schedule:taskAdd,
      }[route] || api.byData("ody-" + route,id);
      setStatus("Guardando…");
      try {
        return await api.guard(key, () => p === pid() && control, async () => {
          await api(path, {method:"POST", body:JSON.stringify({project_id:p,...payload})});
          if (gen !== generation || pid() !== p) return false;
          if (closeOnSuccess) close();
          else if (await refresh()) setStatus("");
          return gen === generation && pid() === p;
        });
      } catch (err) {
        if (gen === generation) setStatus(err.message);
        else showToast(err.message);
        return false;
      }
    }

    // ---------- ciclo de vida ----------
    let lastProject;
    function open(section = "threads") {
      if (lastProject !== pid()) {
        for (const field of dialog.querySelectorAll("input:not([type=datetime-local]),textarea"))
          field.value = "";
        resetEditor();
        capResult.hidden = true;
        capResult.replaceChildren();
        lastProject = pid();
      }
      generation++;
      overview = null;
      researchResult = null;
      galleryItem = null;
      libraryKind = "";
      libraryQuery = "";
      threadsQuery = "";
      libQuery.value = "";
      threadsFilter.value = "";
      setLibraryKind(""); // sincroniza chips con libraryKind vacío
      showSection(section);
      setStatus("");
      render();
      if (!dialog.open) dialog.showModal();
      loadOverview();
    }
    function close() {
      if (dialog.open) dialog.close();
    }

    dialog.addEventListener("close", () => {
      generation++;
    });
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) {
        const r = dialog.getBoundingClientRect();
        const inside =
          e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
        if (!inside) close();
      } else if (e.target.closest("[data-dismiss]")) {
        close();
      }
    });

    return { open, close, defaultChatTitle };
  };
})();
