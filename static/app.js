(() => {
  const state = {
    data: null,
    ws: null,
    view: "squad",
    focusSlotId: 1,
    focusTab: "stream", // stream | final
    focusRightTab: "diff", // diff | preview
    previewMobile: false,
    activeDoc: "CONTEXTO_ETER.md",
    missionMode: "broadcast",
    selectedSlots: new Set([1, 3, 4, 5]),
    missionImages: [], // { path, name, preview }
    diffs: {},
  };

  const AVATARS = { 1: "A1", 2: "H2", 3: "S3", 4: "Q4", 5: "B5", 6: "F0" };

  const EFFORT_LABELS = {
    low: "Bajo",
    medium: "Medio",
    high: "Alto",
    xhigh: "Extra Alto",
    max: "Máximo",
    ultra: "Ultra",
    persistent: "Persistente",
  };

  const els = {
    themeSelect: document.getElementById("themeSelect"),
    miniRoster: document.getElementById("miniRoster"),
    squadGrid: document.getElementById("squadGrid"),
    statAuth: document.getElementById("statAuth"),
    statRunning: document.getElementById("statRunning"),
    statWs: document.getElementById("statWs"),
    pageHeading: document.getElementById("pageHeading"),
    defaultCwdInput: document.getElementById("defaultCwdInput"),
    qualityGatesInput: document.getElementById("qualityGatesInput"),
    quickWorktreeToggle: document.getElementById("quickWorktreeToggle"),
    missionTitle: document.getElementById("missionTitle"),
    missionCwd: document.getElementById("missionCwd"),
    missionPrompt: document.getElementById("missionPrompt"),
    missionPromptLabel: document.getElementById("missionPromptLabel"),
    missionWorktree: document.getElementById("missionWorktree"),
    missionSlotPicker: document.getElementById("missionSlotPicker"),
    teamPromptsContainer: document.getElementById("teamPromptsContainer"),
    missionDropzone: document.getElementById("missionDropzone"),
    missionFileInput: document.getElementById("missionFileInput"),
    missionImgStrip: document.getElementById("missionImgStrip"),
    pipeTitle: document.getElementById("pipeTitle"),
    pipeCwd: document.getElementById("pipeCwd"),
    pipePlanner: document.getElementById("pipePlanner"),
    pipeBuilder: document.getElementById("pipeBuilder"),
    pipeQa: document.getElementById("pipeQa"),
    pipeGoal: document.getElementById("pipeGoal"),
    pipelinesStrip: document.getElementById("pipelinesStrip"),
    kanbanBoard: document.getElementById("kanbanBoard"),
    kbTitle: document.getElementById("kbTitle"),
    kbSlot: document.getElementById("kbSlot"),
    kbWorktree: document.getElementById("kbWorktree"),
    kbDepends: document.getElementById("kbDepends"),
    kbPrompt: document.getElementById("kbPrompt"),
    projectSelect: document.getElementById("projectSelect"),
    docEditor: document.getElementById("docEditor"),
    injectContextToggle: document.getElementById("injectContextToggle"),
    chatFeed: document.getElementById("chatFeed"),
    chatInput: document.getElementById("chatInput"),
    mentionPopup: document.getElementById("mentionPopup"),
    chatTargetSelect: document.getElementById("chatTargetSelect"),
    chatCognitiveMode: document.getElementById("chatCognitiveMode"),
    chatWebMode: document.getElementById("chatWebMode"),
    chatAutoLearnChk: document.getElementById("chatAutoLearnChk"),
    chatResumeChk: document.getElementById("chatResumeChk"),
    agBridgeBadge: document.getElementById("agBridgeBadge"),
    agBridgeDetail: document.getElementById("agBridgeDetail"),
    learnTopicInput: document.getElementById("learnTopicInput"),
    learnTopicBtn: document.getElementById("learnTopicBtn"),
    knowledgeList: document.getElementById("knowledgeList"),
    knowledgeCountBadge: document.getElementById("knowledgeCountBadge"),
    openKnowledgeDocBtn: document.getElementById("openKnowledgeDocBtn"),
    geminiApiKeyInput: document.getElementById("geminiApiKeyInput"),
    geminiModelSelect: document.getElementById("geminiModelSelect"),
    saveGeminiKeyBtn: document.getElementById("saveGeminiKeyBtn"),
    compareGrid: document.getElementById("compareGrid"),
    focusSlotTabs: document.getElementById("focusSlotTabs"),
    focusSplitContainer: document.getElementById("focusSplitContainer"),
    historyList: document.getElementById("historyList"),
    toast: document.getElementById("toast"),
  };

  const HEADINGS = {
    squad: "Escuadrón · 6 Unidades",
    focus: "Foco Split · Agente, Diff & App Preview",
    mission: "Broadcast & Equipo",
    kanban: "Kanban DAG & Pipeline",
    docs: "Docs & Memoria Compartida",
    chat: "Chat Estudio · Odysseus+",
    compare: "Comparador & Diffs en Vivo",
    supervisor: "Supervisor, Temas & MCP",
  };

  let toastTimer = null;
  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.add("is-open");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.remove("is-open"), 3000);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtCtx(n) {
    if (!n) return "";
    return n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);
  }

  function effortLabel(e) {
    return EFFORT_LABELS[e] || e || "Medio";
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    return data;
  }

  function applyTheme(themeName, eterTheme, customTheme) {
    const root = document.documentElement;
    root.setAttribute("data-theme", themeName || "sekai-eter");
    els.themeSelect.value = themeName || "sekai-eter";
    if (eterTheme) {
      root.style.setProperty("--eter-c1", eterTheme.c1 || "#c08cf2");
      root.style.setProperty("--eter-c2", eterTheme.c2 || "#8ea3ff");
      root.style.setProperty("--eter-c3", eterTheme.c3 || "#ff75ac");
    }
    const ct = customTheme || {};
    const map = [
      ["accent", "--accent"],
      ["accent2", "--accent-2"],
      ["bgCanvas", "--bg-canvas"],
      ["radiusPanel", "--radius-panel"],
      ["scrimOpacity", "--scrim-opacity"],
    ];
    map.forEach(([k, cssVar]) => {
      if (ct[k]) root.style.setProperty(cssVar, k === "radiusPanel" ? `${ct[k]}px` : ct[k]);
      else root.style.removeProperty(cssVar);
    });
  }

  function statusLabel(st) {
    return { idle: "En espera", running: "Activo", done: "Listo", error: "Error", stopped: "Detenido" }[st] || st;
  }

  function resolveDisplayModel(slot) {
    const rt = slot.runtime || {};
    const slug = rt.active_model || slot.model || slot.recommended?.model || "auto";
    const found = (slot.available_models || []).find((m) => m.slug === slug);
    const name = found ? found.display_name : slug;
    const eff = rt.active_effort || (slot.model ? slot.effort : slot.recommended?.effort) || slot.effort || "medium";
    return { slug, name, effort: eff, isAuto: !slot.model };
  }

  // Image upload helper (drag/drop or Ctrl+V)
  async function uploadImageFile(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const r = await api("/api/uploads", {
            method: "POST",
            body: JSON.stringify({ filename: file.name || "captura.png", data_url: reader.result }),
          });
          resolve({ path: r.path, name: r.name, preview: reader.result });
        } catch (err) {
          reject(err);
        }
      };
      reader.onerror = () => reject(new Error("No se pudo leer la imagen"));
      reader.readAsDataURL(file);
    });
  }

  function renderMissionImages() {
    els.missionImgStrip.innerHTML = state.missionImages
      .map(
        (img, idx) => `
          <span class="img-chip">
            <img src="${img.preview}" alt="Captura adjunta ${idx + 1}">
            <span>${escapeHtml(img.name)}</span>
            <button type="button" class="btn btn-sm btn-ghost" data-rm-img="${idx}" style="padding:1px 6px;min-height:20px;">×</button>
          </span>`
      )
      .join("");
    els.missionImgStrip.querySelectorAll("[data-rm-img]").forEach((b) => {
      b.addEventListener("click", () => {
        state.missionImages.splice(Number(b.dataset.rmImg), 1);
        renderMissionImages();
      });
    });
  }

  async function handleFiles(files) {
    for (const f of Array.from(files || [])) {
      if (!f.type.startsWith("image/")) continue;
      try {
        const up = await uploadImageFile(f);
        state.missionImages.push(up);
        renderMissionImages();
        showToast(`Captura adjunta: ${up.name}`);
      } catch (err) {
        showToast(err.message);
      }
    }
  }

  function renderTelemetry() {
    if (!state.data) return;
    const slots = state.data.slots || [];
    const logged = slots.filter((s) => s.runtime?.auth?.logged_in).length;
    const running = slots.filter((s) => s.runtime?.status === "running").length;
    els.statAuth.textContent = `${logged}/${slots.length}`;
    els.statRunning.textContent = String(running);
  }

  function renderMiniRoster() {
    if (!state.data) return;
    els.miniRoster.innerHTML = state.data.slots
      .map((s) => {
        const st = s.runtime?.status || "idle";
        const dm = resolveDisplayModel(s);
        return `
          <button class="roster-item" type="button" data-jump-slot="${s.id}" title="${escapeHtml(dm.name)} · ${escapeHtml(effortLabel(dm.effort))}">
            <span class="roster-left">
              <span class="slot-dot" style="background:${escapeHtml(s.accent)}"></span>
              <span class="roster-name">${escapeHtml(s.code)} · ${escapeHtml(dm.name)}</span>
            </span>
            <span class="status-pill status-${escapeHtml(st)}">${escapeHtml(s.reserved && st === "idle" ? "Reserva" : statusLabel(st))}</span>
          </button>`;
      })
      .join("");

    els.miniRoster.querySelectorAll("[data-jump-slot]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openFocusSlot(Number(btn.dataset.jumpSlot));
      });
    });
  }

  function renderConsoleLines(events) {
    if (!events || !events.length) {
      return `<div class="log-line kind-system">Listo para recibir instrucciones del supervisor o de Mission Control.</div>`;
    }
    return events
      .slice(-60)
      .map((ev) => `<div class="log-line kind-${escapeHtml(ev.kind || "event")}">${escapeHtml(ev.text || "")}</div>`)
      .join("");
  }

  function buildModelOptions(slot) {
    const rec = slot.recommended || {};
    const autoLabel = rec.display_name ? `Auto Supervisor (${rec.display_name})` : "Auto Supervisor";
    const opts = [`<option value="" ${!slot.model ? "selected" : ""}>${escapeHtml(autoLabel)}</option>`];
    (slot.available_models || []).forEach((m) => {
      const ctx = fmtCtx(m.context_window);
      const label = ctx ? `${m.display_name} (${ctx})` : m.display_name;
      opts.push(`<option value="${escapeHtml(m.slug)}" ${slot.model === m.slug ? "selected" : ""}>${escapeHtml(label)}</option>`);
    });
    return opts.join("");
  }

  function buildEffortOptions(slot) {
    const models = slot.available_models || [];
    const targetSlug = slot.model || slot.recommended?.model;
    const found = models.find((m) => m.slug === targetSlug) || models[0];
    const efforts = found?.efforts?.length ? found.efforts : ["low", "medium", "high", "xhigh", "max"];
    const cur = slot.effort || slot.recommended?.effort || "medium";
    return efforts
      .map((e) => `<option value="${escapeHtml(e)}" ${cur === e ? "selected" : ""}>${escapeHtml(effortLabel(e))}</option>`)
      .join("");
  }

  function renderSquad() {
    if (!state.data) return;
    const defCwd = state.data.config?.default_cwd || "";
    if (!els.defaultCwdInput.value) els.defaultCwdInput.value = defCwd;
    if (!els.missionCwd.value) els.missionCwd.value = defCwd;
    if (!els.pipeCwd.value) els.pipeCwd.value = defCwd;
    if (els.qualityGatesInput && !els.qualityGatesInput.dataset.loaded) {
      els.qualityGatesInput.value = (state.data.config?.quality_gates || []).join(" ; ");
      els.qualityGatesInput.dataset.loaded = "1";
    }

    els.squadGrid.innerHTML = state.data.slots
      .map((s) => {
        const rt = s.runtime || {};
        const st = rt.status || "idle";
        const logged = Boolean(rt.auth?.logged_in);
        const isRunning = st === "running";
        const dm = resolveDisplayModel(s);
        const rec = s.recommended || {};
        const totals = s.totals || { runs: 0, input_tokens: 0, output_tokens: 0 };
        const totText = totals.runs
          ? `${totals.runs} corridas · ${(totals.input_tokens + totals.output_tokens).toLocaleString()} tok acum.`
          : `Perfil: slot-${s.id}`;
        const noteText = rt.routing_reason || rec.reason || "Listo para enrutamiento automático.";
        const canResume = Boolean(rt.thread_id);

        return `
          <article class="slot-card" data-slot="${s.id}">
            <div class="slot-accent-bar" style="background:${escapeHtml(s.accent)}"></div>
            <div class="slot-head">
              <div class="slot-head-left">
                <div class="agent-avatar" style="color:${escapeHtml(s.accent)};background:${escapeHtml(s.accent)}1f;">${AVATARS[s.id] || `U${s.id}`}</div>
                <div class="slot-id-group">
                  <div class="slot-code-row" style="flex-wrap:wrap;">
                    <span class="slot-code mono-num" style="color:${escapeHtml(s.accent)}">${escapeHtml(s.code)}</span>
                    <span class="status-pill status-${escapeHtml(st)}">${escapeHtml(statusLabel(st))}</span>
                    <span class="model-pill mono-num">
                      ${dm.isAuto ? "Auto · " : ""}${escapeHtml(dm.name)} · ${escapeHtml(effortLabel(dm.effort))}
                    </span>
                    ${s.reserved ? `<span class="reserve-pill">Reserva · Baja cuota</span>` : ""}
                    ${rt.worktree_branch ? `<span class="status-pill status-idle">${escapeHtml(rt.worktree_branch)}</span>` : ""}
                  </div>
                  <h3 class="slot-name">${escapeHtml(s.name)}</h3>
                  <p class="slot-role">${escapeHtml(s.role)}</p>
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="auth-badge ${logged ? "auth-ok" : "auth-missing"}" title="${escapeHtml(rt.auth?.detail || "")}">
                  ${logged ? "Conectada" : "Sin login"}
                </span>
                <button class="btn btn-sm" type="button" data-focus-slot="${s.id}">Foco Split</button>
                <button class="btn btn-sm btn-ghost" type="button" data-toggle-reserve="${s.id}" data-reserved="${s.reserved ? "1" : "0"}">
                  ${s.reserved ? "Activar" : "Reservar"}
                </button>
                <button class="btn btn-sm btn-ghost" type="button" data-login-slot="${s.id}">Login</button>
              </div>
            </div>

            <div class="supervisor-note">
              <span><strong>Criterio:</strong> ${escapeHtml(noteText)}</span>
              ${
                s.model
                  ? `<button class="btn btn-sm btn-ghost" type="button" data-auto-slot="${s.id}" style="padding:3px 8px;font-size:11px;">Volver a Auto</button>`
                  : `<span class="mono-num" style="font-size:11px;color:var(--text-muted);">${(s.available_models || []).length} modelos</span>`
              }
            </div>

            <div class="slot-controls-row">
              <label class="field">
                <span class="field-label">Modelo de la cuenta</span>
                <select class="field-select" data-field="model" data-slot-id="${s.id}">
                  ${buildModelOptions(s)}
                </select>
              </label>
              <label class="field">
                <span class="field-label">Esfuerzo</span>
                <select class="field-select" data-field="effort" data-slot-id="${s.id}">
                  ${buildEffortOptions(s)}
                </select>
              </label>
              <label class="field">
                <span class="field-label">Sandbox</span>
                <select class="field-select" data-field="sandbox" data-slot-id="${s.id}">
                  <option value="workspace-write" ${s.sandbox === "workspace-write" ? "selected" : ""}>workspace-write</option>
                  <option value="read-only" ${s.sandbox === "read-only" ? "selected" : ""}>read-only</option>
                </select>
              </label>
              <button class="btn btn-sm" type="button" data-save-slot="${s.id}">Aplicar</button>
            </div>

            <div class="slot-prompt-bar">
              <input class="field-input" type="text" data-prompt-slot="${s.id}" placeholder="Instrucción directa a ${escapeHtml(s.name)}...">
              ${
                canResume
                  ? `<label style="display:inline-flex;align-items:center;gap:5px;font-size:11px;white-space:nowrap;cursor:pointer;" title="Continuar sesión anterior (${escapeHtml(rt.thread_id)})">
                      <input type="checkbox" data-resume-slot="${s.id}"> Hilo
                    </label>`
                  : ""
              }
              ${
                isRunning
                  ? `<button class="btn btn-sm btn-danger" type="button" data-stop-slot="${s.id}">Detener</button>`
                  : `<button class="btn btn-sm btn-primary" type="button" data-send-slot="${s.id}">Enviar</button>`
              }
            </div>

            <div class="slot-console" data-console-slot="${s.id}">
              ${renderConsoleLines(rt.events)}
            </div>

            <div class="slot-footer mono-num">
              <span>${totText}</span>
              <span>${rt.exit_code !== null && rt.exit_code !== undefined ? `Exit ${rt.exit_code}` : ""}</span>
            </div>
          </article>`;
      })
      .join("");

    els.squadGrid.querySelectorAll("[data-focus-slot]").forEach((btn) => {
      btn.addEventListener("click", () => openFocusSlot(Number(btn.dataset.focusSlot)));
    });

    els.squadGrid.querySelectorAll("[data-login-slot]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const r = await api(`/api/slots/${btn.dataset.loginSlot}/login`, { method: "POST" });
          showToast(r.message || "Terminal abierta");
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    els.squadGrid.querySelectorAll("[data-toggle-reserve]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sid = Number(btn.dataset.toggleReserve);
        const nextVal = btn.dataset.reserved !== "1";
        await api(`/api/slots/${sid}`, { method: "PATCH", body: JSON.stringify({ reserved: nextVal }) });
        if (nextVal) state.selectedSlots.delete(sid);
        else state.selectedSlots.add(sid);
        showToast(nextVal ? `Slot ${sid} puesto en reserva` : `Slot ${sid} activado`);
      });
    });

    els.squadGrid.querySelectorAll("[data-auto-slot]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/slots/${btn.dataset.autoSlot}`, { method: "PATCH", body: JSON.stringify({ model: "" }) });
        showToast(`Slot ${btn.dataset.autoSlot} vuelto a Auto Supervisor`);
      });
    });

    els.squadGrid.querySelectorAll("[data-save-slot]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sid = btn.dataset.saveSlot;
        const model = els.squadGrid.querySelector(`[data-field="model"][data-slot-id="${sid}"]`).value;
        const effort = els.squadGrid.querySelector(`[data-field="effort"][data-slot-id="${sid}"]`).value;
        const sandbox = els.squadGrid.querySelector(`[data-field="sandbox"][data-slot-id="${sid}"]`).value;
        await api(`/api/slots/${sid}`, { method: "PATCH", body: JSON.stringify({ model, effort, sandbox }) });
        showToast(`Slot ${sid} actualizado`);
      });
    });

    els.squadGrid.querySelectorAll("[data-send-slot]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sid = btn.dataset.sendSlot;
        const input = els.squadGrid.querySelector(`[data-prompt-slot="${sid}"]`);
        const resumeBox = els.squadGrid.querySelector(`[data-resume-slot="${sid}"]`);
        const prompt = input.value.trim();
        if (!prompt) return;
        try {
          await api(`/api/slots/${sid}/dispatch`, {
            method: "POST",
            body: JSON.stringify({
              prompt,
              cwd: els.defaultCwdInput.value.trim() || state.data.config.default_cwd,
              use_worktree: els.quickWorktreeToggle.checked,
              resume: Boolean(resumeBox && resumeBox.checked),
              auto_route: true,
            }),
          });
          input.value = "";
          showToast(`Instrucción enviada a Slot ${sid}`);
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    els.squadGrid.querySelectorAll("[data-stop-slot]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/slots/${btn.dataset.stopSlot}/stop`, { method: "POST" });
        showToast(`Slot ${btn.dataset.stopSlot} detenido`);
      });
    });

    els.squadGrid.querySelectorAll("[data-console-slot]").forEach((box) => {
      box.scrollTop = box.scrollHeight;
    });
  }

  function renderMissionComposer() {
    if (!state.data) return;
    els.missionSlotPicker.innerHTML = state.data.slots
      .map((s) => {
        const sel = state.selectedSlots.has(s.id);
        const dm = resolveDisplayModel(s);
        return `
          <button class="slot-chip ${sel ? "is-selected" : ""}" type="button" data-pick-slot="${s.id}">
            <span class="slot-dot" style="background:${escapeHtml(s.accent)}"></span>
            ${escapeHtml(s.code)} · ${escapeHtml(dm.name)}${s.reserved ? " (Reserva)" : ""}
          </button>`;
      })
      .join("");

    els.missionSlotPicker.querySelectorAll("[data-pick-slot]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.pickSlot);
        if (state.selectedSlots.has(id)) state.selectedSlots.delete(id);
        else state.selectedSlots.add(id);
        renderMissionComposer();
      });
    });

    const isTeam = state.missionMode === "team";
    els.missionPromptLabel.textContent = isTeam
      ? "Contexto global de equipo (heredado por los slots sin prompt específico)"
      : "Instrucción maestra (enviada en paralelo a los slots seleccionados)";
    els.teamPromptsContainer.style.display = isTeam ? "flex" : "none";

    if (isTeam) {
      els.teamPromptsContainer.innerHTML = state.data.slots
        .filter((s) => state.selectedSlots.has(s.id))
        .map(
          (s) => `
            <label class="field">
              <span class="field-label">${escapeHtml(s.code)} · ${escapeHtml(s.name)} — ${escapeHtml(s.role)}</span>
              <textarea class="field-textarea" rows="2" data-team-prompt="${s.id}" placeholder="Instrucción específica para ${escapeHtml(s.role)} (opcional)..."></textarea>
            </label>`
        )
        .join("");
    }
  }

  function renderKanban() {
    if (!state.data) return;
    const pipes = (state.data.pipelines || []).slice().reverse();
    els.pipelinesStrip.innerHTML = pipes
      .map(
        (p) => `
            <div class="history-row">
              <div>
                <strong>Pipeline: ${escapeHtml(p.title)}</strong>
                <span class="status-pill status-${escapeHtml(p.status)}" style="margin-left:8px;">${escapeHtml(p.stage)}</span>
                ${p.qa_verdict ? `<span class="model-pill mono-num" style="margin-left:6px;">QA: ${escapeHtml(p.qa_verdict)}</span>` : ""}
                ${p.repair_rounds ? `<span class="reserve-pill" style="margin-left:6px;">Auto-reparado ×${p.repair_rounds}</span>` : ""}
                ${p.summary ? `<div style="font-size:11.5px;color:var(--text-secondary);margin-top:4px;">${escapeHtml(p.summary)}</div>` : ""}
              </div>
              <span class="mono-num" style="font-size:11px;color:var(--text-muted);">Slots ${p.planner_slot} → ${p.builder_slot} → ${p.qa_slot}</span>
            </div>`
      )
      .join("");

    const cols = [
      { key: "backlog", label: "Cola" },
      { key: "running", label: "Ejecutando" },
      { key: "review", label: "En Revisión" },
      { key: "done", label: "Aprobado" },
    ];
    const tasks = state.data.kanban || [];
    const byId = Object.fromEntries(tasks.map((t) => [t.id, t]));
    if (els.kbDepends) {
      const prev = els.kbDepends.value;
      els.kbDepends.innerHTML =
        `<option value="">Sin dependencia (lista para arrancar)</option>` +
        tasks.map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.title)} (${escapeHtml(t.column_name)})</option>`).join("");
      els.kbDepends.value = prev;
    }
    els.kanbanBoard.innerHTML = cols
      .map((c) => {
        const items = tasks.filter((t) => t.column_name === c.key);
        return `
          <div class="kanban-col">
            <div class="kanban-col-head">
              <span>${c.label}</span>
              <span class="status-pill status-idle mono-num">${items.length}</span>
            </div>
            ${
              items.length
                ? items
                    .map((t) => {
                      const dep = t.depends_on ? byId[t.depends_on] : null;
                      const blocked = dep && dep.column_name !== "done";
                      return `
                        <article class="kanban-card">
                          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                            <h4 class="kanban-card-title">${escapeHtml(t.title)}</h4>
                            <span class="status-pill status-idle mono-num">S${t.slot_id}</span>
                          </div>
                          ${dep ? `<span class="reserve-pill" style="width:fit-content;">${blocked ? "Bloqueada" : "Lista"} ← ${escapeHtml(dep.title)}</span>` : ""}
                          <p class="kanban-card-prompt">${escapeHtml(t.prompt)}</p>
                          <div style="display:flex;gap:6px;flex-wrap:wrap;">
                            ${c.key === "backlog" && !blocked ? `<button class="btn btn-sm btn-primary" type="button" data-kb-launch="${t.id}">Lanzar</button>` : ""}
                            ${c.key === "review" ? `<button class="btn btn-sm btn-primary" type="button" data-kb-approve="${t.id}">Aprobar</button>` : ""}
                            <button class="btn btn-sm btn-ghost" type="button" data-kb-del="${t.id}">Quitar</button>
                          </div>
                        </article>`;
                    })
                    .join("")
                : `<span style="font-size:11.5px;color:var(--text-muted);">Vacío</span>`
            }
          </div>`;
      })
      .join("");

    els.kanbanBoard.querySelectorAll("[data-kb-launch]").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await api(`/api/kanban/${b.dataset.kbLaunch}/launch`, { method: "POST" });
          showToast("Tarjeta lanzada al escuadrón");
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    els.kanbanBoard.querySelectorAll("[data-kb-approve]").forEach((b) => {
      b.addEventListener("click", async () => {
        await api(`/api/kanban/${b.dataset.kbApprove}`, { method: "PATCH", body: JSON.stringify({ column_name: "done" }) });
        showToast("Tarjeta aprobada");
      });
    });

    els.kanbanBoard.querySelectorAll("[data-kb-del]").forEach((b) => {
      b.addEventListener("click", async () => {
        await api(`/api/kanban/${b.dataset.kbDel}`, { method: "DELETE" });
      });
    });
  }

  function formatDiff(diffText) {
    if (!diffText || !diffText.trim()) return `<span style="color:var(--text-muted)">Sin cambios en Git.</span>`;
    return diffText
      .split("\n")
      .slice(0, 260)
      .map((line) => {
        const esc = escapeHtml(line);
        if (line.startsWith("+") && !line.startsWith("+++")) return `<span class="diff-add">${esc}</span>`;
        if (line.startsWith("-") && !line.startsWith("---")) return `<span class="diff-del">${esc}</span>`;
        if (line.startsWith("@@")) return `<span class="diff-hunk">${esc}</span>`;
        return esc;
      })
      .join("\n");
  }

  async function refreshDiffs() {
    if (!state.data) return;
    await Promise.all(
      state.data.slots.map(async (s) => {
        try {
          state.diffs[s.id] = await api(`/api/slots/${s.id}/diff`);
        } catch {
          state.diffs[s.id] = { diff: "", files: 0, worktree: false };
        }
      })
    );
    renderCompare();
  }

  function renderCompare() {
    if (!state.data) return;
    els.compareGrid.innerHTML = state.data.slots
      .map((s) => {
        const rt = s.runtime || {};
        const dm = resolveDisplayModel(s);
        const d = state.diffs[s.id] || { diff: "", files: 0, worktree: false };
        return `
          <article class="compare-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div>
                <span class="slot-code" style="color:${escapeHtml(s.accent)}">${escapeHtml(s.code)}</span>
                <strong style="margin-left:6px;">${escapeHtml(s.name)}</strong>
                <span class="model-pill mono-num" style="margin-left:6px;">${escapeHtml(dm.name)} · ${escapeHtml(effortLabel(dm.effort))}</span>
              </div>
              <span class="status-pill status-${escapeHtml(rt.status || "idle")}">${escapeHtml(statusLabel(rt.status || "idle"))}</span>
            </div>
            <div class="compare-output">${escapeHtml(rt.last_message || "Aún sin respuesta final.")}</div>
            <div style="display:flex;align-items:center;justify-content:space-between;font-size:11px;color:var(--text-muted);">
              <span>Git Diff (${d.files || 0} archivos)${d.branch ? ` · ${escapeHtml(d.branch)}` : ""}</span>
              <div style="display:flex;gap:6px;">
                ${
                  d.worktree
                    ? `<button class="btn btn-sm btn-primary" type="button" data-apply-wt="${s.id}">Aplicar</button>
                       <button class="btn btn-sm btn-ghost" type="button" data-clean-wt="${s.id}">Limpiar</button>`
                    : ""
                }
              </div>
            </div>
            <div class="diff-viewer">${formatDiff(d.diff)}</div>
            <div class="diff-feedback-bar">
              <input class="field-input" type="text" data-fb-input="${s.id}" placeholder="Pedir corrección sobre este diff (continúa el hilo)...">
              <button class="btn btn-sm" type="button" data-fb-send="${s.id}">Corregir</button>
            </div>
          </article>`;
      })
      .join("");

    els.compareGrid.querySelectorAll("[data-apply-wt]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const r = await api(`/api/slots/${btn.dataset.applyWt}/worktree/apply`, { method: "POST" });
          showToast(r.message);
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    els.compareGrid.querySelectorAll("[data-clean-wt]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const r = await api(`/api/slots/${btn.dataset.cleanWt}/worktree/cleanup`, { method: "POST" });
        showToast(r.message);
        refreshDiffs();
      });
    });

    els.compareGrid.querySelectorAll("[data-fb-send]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sid = btn.dataset.fbSend;
        const inp = els.compareGrid.querySelector(`[data-fb-input="${sid}"]`);
        const fb = inp.value.trim();
        if (!fb) return;
        try {
          await api(`/api/slots/${sid}/diff-feedback`, { method: "POST", body: JSON.stringify({ feedback: fb }) });
          inp.value = "";
          showToast(`Corrección enviada a Slot ${sid} sobre su worktree`);
          switchView("squad");
        } catch (err) {
          showToast(err.message);
        }
      });
    });
  }

  function renderHistory() {
    if (!state.data) return;
    const list = state.data.recent_runs || [];
    if (!list.length) {
      els.historyList.innerHTML = `<div style="color:var(--text-muted);font-size:12px;">Sin corridas registradas en SQLite aún.</div>`;
      return;
    }
    els.historyList.innerHTML = list
      .map(
        (r) => `
          <div class="history-row">
            <div>
              <strong>Slot ${r.slot_id} · ${escapeHtml(r.model || "auto")} (${escapeHtml(effortLabel(r.effort))})</strong>
              <span class="status-pill status-${escapeHtml(r.status || "idle")}" style="margin-left:6px;">${escapeHtml(statusLabel(r.status || "idle"))}</span>
              <div style="font-size:11.5px;color:var(--text-secondary);margin-top:4px;">${escapeHtml((r.prompt || "").slice(0, 180))}</div>
            </div>
            <div class="mono-num" style="font-size:11px;color:var(--text-muted);text-align:right;white-space:nowrap;">
              ${((r.input_tokens || 0) + (r.output_tokens || 0)).toLocaleString()} tok<br>
              ${new Date((r.started_at || 0) * 1000).toLocaleString()}
            </div>
          </div>`
      )
      .join("");
  }

  async function openFocusSlot(slotId) {
    state.focusSlotId = slotId;
    switchView("focus");
    await refreshFocusDiff();
  }

  async function refreshFocusDiff() {
    if (!state.data) return;
    try {
      state.diffs[state.focusSlotId] = await api(`/api/slots/${state.focusSlotId}/diff`);
    } catch {
      state.diffs[state.focusSlotId] = { diff: "", status: "", files: 0, worktree: false };
    }
    renderFocus();
  }

  function renderFocus() {
    if (!state.data || !els.focusSlotTabs || !els.focusSplitContainer) return;
    els.focusSlotTabs.innerHTML = state.data.slots
      .map((s) => {
        const active = s.id === state.focusSlotId;
        const dm = resolveDisplayModel(s);
        return `
          <button class="slot-chip ${active ? "is-selected" : ""}" type="button" data-switch-focus="${s.id}">
            <span class="slot-dot" style="background:${escapeHtml(s.accent)}"></span>
            ${escapeHtml(s.code)} · ${escapeHtml(s.name)} (${escapeHtml(dm.name)})
          </button>`;
      })
      .join("");

    els.focusSlotTabs.querySelectorAll("[data-switch-focus]").forEach((b) => {
      b.addEventListener("click", () => openFocusSlot(Number(b.dataset.switchFocus)));
    });

    const s = state.data.slots.find((x) => x.id === state.focusSlotId) || state.data.slots[0];
    if (!s) return;
    const rt = s.runtime || {};
    const st = rt.status || "idle";
    const isRunning = st === "running";
    const dm = resolveDisplayModel(s);
    const d = state.diffs[s.id] || { diff: "", status: "", files: 0, worktree: false };
    const statusLines = (d.status || "").split("\n").filter((x) => x.trim());

    els.focusSplitContainer.innerHTML = `
      <div class="focus-pane">
        <div class="slot-head">
          <div class="slot-head-left">
            <div class="agent-avatar" style="color:${escapeHtml(s.accent)};background:${escapeHtml(s.accent)}1f;">${AVATARS[s.id] || `U${s.id}`}</div>
            <div class="slot-id-group">
              <div class="slot-code-row" style="flex-wrap:wrap;">
                <span class="slot-code mono-num" style="color:${escapeHtml(s.accent)}">${escapeHtml(s.code)}</span>
                <span class="status-pill status-${escapeHtml(st)}">${escapeHtml(statusLabel(st))}</span>
                <span class="model-pill mono-num">${dm.isAuto ? "Auto · " : ""}${escapeHtml(dm.name)} · ${escapeHtml(effortLabel(dm.effort))}</span>
              </div>
              <h3 class="slot-name">${escapeHtml(s.name)}</h3>
              <p class="slot-role">${escapeHtml(s.role)}</p>
            </div>
          </div>
          <div class="mode-switch">
            <button class="mode-btn ${state.focusTab === "stream" ? "is-active" : ""}" type="button" data-ftab="stream">Stream</button>
            <button class="mode-btn ${state.focusTab === "final" ? "is-active" : ""}" type="button" data-ftab="final">Respuesta</button>
          </div>
        </div>

        <div class="focus-stream" id="focusStreamBox">
          ${
            state.focusTab === "final"
              ? `<div class="log-line kind-assistant">${escapeHtml(rt.last_message || "Aún sin respuesta final.")}</div>`
              : renderConsoleLines(rt.events)
          }
        </div>

        <div class="panel-box cream-panel" style="padding:14px;">
          <textarea id="focusPromptInput" class="field-textarea" rows="3" placeholder="Enviar orden o seguimiento a ${escapeHtml(s.name)}..."></textarea>
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div style="display:flex;gap:14px;align-items:center;font-size:12px;">
              ${
                rt.thread_id
                  ? `<label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;"><input id="focusResumeChk" type="checkbox" checked> Continuar hilo</label>`
                  : `<span style="opacity:0.7;">Hilo nuevo</span>`
              }
              <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;"><input id="focusWorktreeChk" type="checkbox" ${rt.worktree_path || els.quickWorktreeToggle.checked ? "checked" : ""}> Worktree</label>
            </div>
            ${
              isRunning
                ? `<button id="focusStopBtn" class="btn btn-sm btn-danger" type="button">Detener</button>`
                : `<button id="focusSendBtn" class="btn btn-sm btn-primary" type="button">Enviar a ${escapeHtml(s.code)}</button>`
            }
          </div>
        </div>
      </div>

      <div class="focus-pane">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <div>
            <h3 class="panel-title">Workspace &amp; Preview</h3>
            <div class="mono-num" style="font-size:11px;color:var(--text-muted);margin-top:2px;">
              ${escapeHtml(rt.cwd || state.data.config?.default_cwd || "")}${d.branch ? ` · ${escapeHtml(d.branch)}` : ""}${d.commits ? ` · +${d.commits} commit(s)` : ""}
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <div class="mode-switch">
              <button class="mode-btn ${state.focusRightTab === "diff" ? "is-active" : ""}" type="button" data-frtab="diff">Diff</button>
              <button class="mode-btn ${state.focusRightTab === "preview" ? "is-active" : ""}" type="button" data-frtab="preview">App Preview</button>
            </div>
          </div>
        </div>

        ${
          state.focusRightTab === "preview"
            ? (() => {
                const pv = (state.data.previews || {})[s.id];
                const url = pv && pv.running ? pv.url : "";
                return `
                  <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                    <input id="focusPreviewCmd" class="field-input" style="flex:1;min-width:180px;" type="text" placeholder="Comando opcional (vacío = http.server en static/ · usa {PORT})" value="${escapeHtml(pv?.command || "")}">
                    ${
                      url
                        ? `<button id="focusPreviewReload" class="btn btn-sm" type="button">Recargar</button>
                           <button id="focusPreviewMob" class="btn btn-sm btn-ghost" type="button">${state.previewMobile ? "Desktop" : "Móvil 390px"}</button>
                           <a class="btn btn-sm btn-ghost" href="${escapeHtml(url)}" target="_blank" rel="noopener">Abrir</a>
                           <button id="focusPreviewStop" class="btn btn-sm btn-danger" type="button">Detener</button>`
                        : `<button id="focusPreviewStart" class="btn btn-sm btn-primary" type="button">Iniciar Preview</button>`
                    }
                  </div>
                  <div class="preview-frame-wrap">
                    ${
                      url
                        ? `<iframe id="focusPreviewIframe" class="preview-iframe ${state.previewMobile ? "is-mobile" : ""}" src="${escapeHtml(url)}" title="App Preview local ${escapeHtml(s.code)}"></iframe>`
                        : `<div style="align-self:center;color:var(--text-muted);font-size:12px;">Inicia App Preview para ver el worktree corriendo en <code>http://127.0.0.1:${8100 + s.id}</code> (origen local aislado).</div>`
                    }
                  </div>`;
              })()
            : `
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          ${
            d.apply_check && d.diff
              ? `<span class="status-pill ${d.apply_check.can_apply ? "status-done" : "status-error"}" title="${escapeHtml(d.apply_check.detail || "")}">${d.apply_check.can_apply ? "Sin conflictos" : "Conflictos"}</span>`
              : ""
          }
          <button id="focusRunGatesBtn" class="btn btn-sm btn-ghost" type="button">Correr Gates</button>
          <button id="focusFairySumBtn" class="btn btn-sm btn-ghost" type="button" title="Resumir diff y sugerir commit usando Ollama local ($0)">Resumen $0</button>
          ${
            d.worktree
              ? `<button id="focusApplyWt" class="btn btn-sm btn-primary" type="button">Aplicar al repo</button>
                 <button id="focusCleanWt" class="btn btn-sm btn-ghost" type="button">Limpiar</button>`
              : ""
          }
        </div>

        ${
          (d.quality_gates || rt.quality_gates || []).length
            ? `<div style="display:flex;gap:6px;flex-wrap:wrap;">${(d.quality_gates || rt.quality_gates)
                .map(
                  (g) =>
                    `<span class="status-pill ${g.ok ? "status-done" : "status-error"}" title="${escapeHtml(g.output || "")}">${g.ok ? "PASS" : "FAIL"} · ${escapeHtml(g.command.slice(0, 36))}</span>`
                )
                .join("")}</div>`
            : ""
        }

        <div id="focusFairyBox" class="supervisor-note" style="display:none;"></div>

        <div class="focus-files-list">
          ${
            statusLines.length
              ? statusLines.map((ln) => `<div>${escapeHtml(ln)}</div>`).join("")
              : `<span style="color:var(--text-muted);">Sin archivos modificados en Git.</span>`
          }
        </div>

        <div class="focus-diff">${formatDiff(d.diff)}</div>

        ${
          d.worktree
            ? `<input id="focusCommitMsgInput" class="field-input" type="text" placeholder="Mensaje de commit opcional al aplicar (o pulsa Resumen $0)...">`
            : ""
        }

        <div class="diff-feedback-bar">
          <input id="focusDiffFbInput" class="field-input" type="text" placeholder="Pedir corrección sobre este diff...">
          <button id="focusDiffFbBtn" class="btn btn-sm" type="button">Corregir</button>
        </div>`
        }
      </div>
    `;

    const box = document.getElementById("focusStreamBox");
    if (box) box.scrollTop = box.scrollHeight;

    els.focusSplitContainer.querySelectorAll("[data-ftab]").forEach((b) => {
      b.addEventListener("click", () => {
        state.focusTab = b.dataset.ftab;
        renderFocus();
      });
    });

    els.focusSplitContainer.querySelectorAll("[data-frtab]").forEach((b) => {
      b.addEventListener("click", () => {
        state.focusRightTab = b.dataset.frtab;
        renderFocus();
      });
    });

    const pvStart = document.getElementById("focusPreviewStart");
    if (pvStart) {
      pvStart.addEventListener("click", async () => {
        const cmd = document.getElementById("focusPreviewCmd").value.trim();
        try {
          const r = await api(`/api/slots/${s.id}/preview/start`, {
            method: "POST",
            body: JSON.stringify({ command: cmd || null }),
          });
          showToast(`Preview iniciado en ${r.url}`);
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const pvStop = document.getElementById("focusPreviewStop");
    if (pvStop) {
      pvStop.addEventListener("click", async () => {
        await api(`/api/slots/${s.id}/preview/stop`, { method: "POST" });
        showToast("Preview detenido");
      });
    }
    const pvReload = document.getElementById("focusPreviewReload");
    if (pvReload) {
      pvReload.addEventListener("click", () => {
        const ifr = document.getElementById("focusPreviewIframe");
        if (ifr) ifr.src = ifr.src;
      });
    }
    const pvMob = document.getElementById("focusPreviewMob");
    if (pvMob) {
      pvMob.addEventListener("click", () => {
        state.previewMobile = !state.previewMobile;
        renderFocus();
      });
    }

    const sendBtn = document.getElementById("focusSendBtn");
    if (sendBtn) {
      sendBtn.addEventListener("click", async () => {
        const prompt = document.getElementById("focusPromptInput").value.trim();
        if (!prompt) return;
        const resumeChk = document.getElementById("focusResumeChk");
        const wtChk = document.getElementById("focusWorktreeChk");
        try {
          await api(`/api/slots/${s.id}/dispatch`, {
            method: "POST",
            body: JSON.stringify({
              prompt,
              cwd: els.defaultCwdInput.value.trim() || state.data.config.default_cwd,
              use_worktree: Boolean(wtChk && wtChk.checked),
              resume: Boolean(resumeChk && resumeChk.checked),
              auto_route: true,
            }),
          });
          document.getElementById("focusPromptInput").value = "";
          showToast(`Enviado a ${s.code}`);
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    const stopBtn = document.getElementById("focusStopBtn");
    if (stopBtn) {
      stopBtn.addEventListener("click", async () => {
        await api(`/api/slots/${s.id}/stop`, { method: "POST" });
        showToast(`${s.code} detenido`);
      });
    }

    const applyBtn = document.getElementById("focusApplyWt");
    if (applyBtn) {
      applyBtn.addEventListener("click", async () => {
        try {
          const cmEl = document.getElementById("focusCommitMsgInput");
          const commit_message = cmEl ? cmEl.value.trim() : "";
          const r = await api(`/api/slots/${s.id}/worktree/apply`, {
            method: "POST",
            body: JSON.stringify({ commit_message: commit_message || null }),
          });
          showToast(r.message);
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    const gatesBtn = document.getElementById("focusRunGatesBtn");
    if (gatesBtn) {
      gatesBtn.addEventListener("click", async () => {
        showToast("Ejecutando Quality Gates...");
        try {
          const r = await api(`/api/slots/${s.id}/quality-gates`, { method: "POST" });
          showToast(r.ok ? "Quality Gates: PASS" : "Quality Gates: FAIL");
          refreshFocusDiff();
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    const fairyBtn = document.getElementById("focusFairySumBtn");
    if (fairyBtn) {
      fairyBtn.addEventListener("click", async () => {
        showToast("Fairy Local (RTX 3050 · $0) analizando diff...");
        try {
          const r = await api(`/api/slots/${s.id}/summarize-diff`, { method: "POST" });
          const box = document.getElementById("focusFairyBox");
          if (box) {
            box.style.display = "flex";
            box.innerHTML = `<span><strong>Fairy Local ($0):</strong> ${escapeHtml(r.summary || "")}</span>`;
          }
          const cmEl = document.getElementById("focusCommitMsgInput");
          if (cmEl && r.commit_message) cmEl.value = r.commit_message;
          showToast("Resumen local listo ($0)");
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    const cleanBtn = document.getElementById("focusCleanWt");
    if (cleanBtn) {
      cleanBtn.addEventListener("click", async () => {
        const r = await api(`/api/slots/${s.id}/worktree/cleanup`, { method: "POST" });
        showToast(r.message);
        refreshFocusDiff();
      });
    }

    const fbBtn = document.getElementById("focusDiffFbBtn");
    if (fbBtn) {
      fbBtn.addEventListener("click", async () => {
        const fb = document.getElementById("focusDiffFbInput").value.trim();
        if (!fb) return;
        try {
          await api(`/api/slots/${s.id}/diff-feedback`, { method: "POST", body: JSON.stringify({ feedback: fb }) });
          document.getElementById("focusDiffFbInput").value = "";
          showToast(`Corrección enviada a ${s.code}`);
        } catch (err) {
          showToast(err.message);
        }
      });
    }
  }

  function renderProjectsAndDocs() {
    if (!state.data) return;
    const proj = state.data.active_project;
    const projs = state.data.projects || [];
    if (els.projectSelect && projs.length) {
      els.projectSelect.innerHTML = projs
        .map((p) => `<option value="${escapeHtml(p.id)}" ${proj && p.id === proj.id ? "selected" : ""}>Proyecto: ${escapeHtml(p.name)}</option>`)
        .join("");
    }
    if (proj && els.injectContextToggle) {
      els.injectContextToggle.checked = Boolean(proj.inject_context);
    }
    if (els.docEditor && document.activeElement !== els.docEditor) {
      els.docEditor.value = (state.data.docs || {})[state.activeDoc] || "";
    }
    document.querySelectorAll("#docTabs [data-doc]").forEach((b) => {
      b.classList.toggle("is-selected", b.dataset.doc === state.activeDoc);
    });
  }

  function renderMarkdown(raw) {
    if (!raw) return "";
    const text = String(raw);
    const codeBlocks = [];
    const withPlaceholders = text.replace(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push(`<pre><code>${escapeHtml(code.replace(/\n$/, ""))}</code></pre>`);
      return `\u0000CODEBLOCK_${idx}\u0000`;
    });

    const formatInline = (line) => {
      let s = escapeHtml(line);
      s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
      s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      s = s.replace(/(^|[^\*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
      s = s.replace(
        /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
        '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
      );
      s = s.replace(
        /(^|[\s(>])(https?:\/\/[^\s<)]+)/g,
        '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>'
      );
      s = s.replace(
        /(^|[\s(>])(@(?:antigravity|supervisor|agy|astra|hoshimi|silver|sol|stelle|qa|blade|fairy|local|todos|all|consejo|debate|unit-?0?[0-6]))\b/gi,
        '$1<span class="mention-tag">$2</span>'
      );
      return s;
    };

    const lines = withPlaceholders.split("\n");
    const htmlParts = [];
    let inUl = false;
    let inOl = false;

    const closeLists = () => {
      if (inUl) {
        htmlParts.push("</ul>");
        inUl = false;
      }
      if (inOl) {
        htmlParts.push("</ol>");
        inOl = false;
      }
    };

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        closeLists();
        continue;
      }
      const cbMatch = trimmed.match(/^\u0000CODEBLOCK_(\d+)\u0000$/);
      if (cbMatch) {
        closeLists();
        htmlParts.push(codeBlocks[Number(cbMatch[1])] || "");
        continue;
      }
      const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
      if (ulMatch) {
        if (inOl) {
          htmlParts.push("</ol>");
          inOl = false;
        }
        if (!inUl) {
          htmlParts.push("<ul>");
          inUl = true;
        }
        htmlParts.push(`<li>${formatInline(ulMatch[1])}</li>`);
        continue;
      }
      const olMatch = trimmed.match(/^\d+[.)]\s+(.+)$/);
      if (olMatch) {
        if (inUl) {
          htmlParts.push("</ul>");
          inUl = false;
        }
        if (!inOl) {
          htmlParts.push("<ol>");
          inOl = true;
        }
        htmlParts.push(`<li>${formatInline(olMatch[1])}</li>`);
        continue;
      }
      closeLists();
      const hMatch = trimmed.match(/^#{1,4}\s+(.+)$/);
      if (hMatch) {
        htmlParts.push(`<p><strong>${formatInline(hMatch[1])}</strong></p>`);
      } else {
        htmlParts.push(`<p>${formatInline(trimmed)}</p>`);
      }
    }
    closeLists();
    return htmlParts.join("");
  }

  function renderKnowledge() {
    if (!state.data || !els.knowledgeList) return;
    const bridge = state.data.antigravity_bridge || {};
    if (els.agBridgeBadge) {
      if (bridge.supervisor_typing) {
        els.agBridgeBadge.textContent = "Respondiendo...";
        els.agBridgeBadge.className = "status-pill status-running";
      } else if (bridge.listener_active) {
        els.agBridgeBadge.textContent = "En escucha · 0% CPU";
        els.agBridgeBadge.className = "status-pill status-done";
      } else if (bridge.gemini_api_configured) {
        els.agBridgeBadge.textContent = "MCP + Gemini Live";
        els.agBridgeBadge.className = "status-pill status-done";
      } else if (bridge.mcp_registered) {
        els.agBridgeBadge.textContent = bridge.pending_count ? `MCP · ${bridge.pending_count} en buzón` : "MCP Conectado";
        els.agBridgeBadge.className = bridge.pending_count ? "status-pill status-running" : "status-pill status-done";
      } else {
        els.agBridgeBadge.textContent = "CLI Listo";
        els.agBridgeBadge.className = "status-pill status-idle";
      }
    }
    if (els.agBridgeDetail) {
      els.agBridgeDetail.innerHTML = bridge.listener_active
        ? "Agente Antigravity activo en reposo (0% CPU). Etiquétame con <code>@antigravity</code> y respondo al instante."
        : bridge.gemini_api_configured
          ? "Supervisor Antigravity responde 24/7 en Chat Estudio + MCP global activo."
          : "Usa <code>@antigravity</code> para enviar a mi buzón MCP o activar escucha en vivo.";
    }

    const entries = state.data.knowledge || [];
    if (els.knowledgeCountBadge) {
      els.knowledgeCountBadge.textContent = `${entries.length} ${entries.length === 1 ? "tema" : "temas"}`;
    }
    if (!entries.length) {
      els.knowledgeList.innerHTML = `<div style="font-size:12px;color:var(--text-muted);padding:12px 4px;line-height:1.5;">Fairy aún no ha guardado temas nuevos. Usa <code>/deep</code>, <code>/regla</code> o escribe un tema arriba para consolidar memoria A-MEM.</div>`;
      return;
    }
    els.knowledgeList.innerHTML = entries
      .map((item) => {
        const dt = item.updated_at ? new Date(item.updated_at * 1000).toLocaleDateString() : "";
        const srcCount = (item.sources || []).length;
        const revs = Number(item.revisions || 1);
        const links = Array.isArray(item.links) ? item.links : [];
        const linksHtml = links.length
          ? `<div class="knowledge-links">${links.map((l) => `<span class="knowledge-link-chip">↔ ${escapeHtml(l.slice(0, 26))}</span>`).join("")}</div>`
          : "";
        return `
          <article class="knowledge-card">
            <div class="knowledge-card-head">
              <div class="knowledge-card-title">${escapeHtml(item.topic)}</div>
              <button class="btn btn-sm btn-ghost" type="button" data-del-knowledge="${escapeHtml(item.id)}" aria-label="Eliminar conocimiento" style="padding:1px 7px;font-size:11px;">×</button>
            </div>
            <div class="knowledge-card-summary">${escapeHtml(item.summary || "")}</div>
            ${linksHtml}
            <div class="knowledge-card-meta">
              <span>${escapeHtml(dt)} · v${revs} · ${escapeHtml(item.origin || "web")}</span>
              <span>${srcCount ? `${srcCount} fuentes` : "ACE/local"}</span>
            </div>
          </article>`;
      })
      .join("");

    els.knowledgeList.querySelectorAll("[data-del-knowledge]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/knowledge/${btn.dataset.delKnowledge}`, { method: "DELETE" });
        showToast("Entrada eliminada de KNOWLEDGE.md");
      });
    });
  }

  function renderChat() {
    if (!state.data || !els.chatFeed) return;
    const msgs = state.data.chat_messages || [];
    const runningSlots = (state.data.slots || []).filter((s) => s.runtime?.status === "running");

    if (!msgs.length && !runningSlots.length) {
      els.chatFeed.innerHTML = `
        <div class="chat-empty-state">
          <h3 class="chat-empty-title">Chat Estudio · Fairy Web &amp; Escuadrón</h3>
          <p style="margin:0;font-size:13.5px;line-height:1.6;">
            Conversa con <strong>UNIT-06 · Fairy Local</strong> (RTX 3050 · $0 · con búsqueda web en vivo y memoria <code>KNOWLEDGE.md</code>) o selecciona <strong>Comparar ×3</strong> para contrastar a Astra, Sol y Fairy en paralelo.
          </p>
          <p style="margin:0;font-size:12px;color:var(--text-muted);">
            Atajos: <code>Enter</code> envía · <code>Shift+Enter</code> nueva línea · <code>/web &lt;consulta&gt;</code> fuerza búsqueda · <code>/aprender &lt;tema&gt;</code> investiga y guarda conocimiento.
          </p>
        </div>`;
      return;
    }

    const savedHtml = msgs
      .map((m) => {
        const isUser = m.role === "user";
        const isSupervisor = !isUser && m.slot_id === 0;
        const slot = m.slot_id ? state.data.slots.find((x) => x.id === m.slot_id) : null;
        const header = isUser
          ? "Tú (Eter)"
          : isSupervisor
            ? `UNIT-00 · Antigravity Supervisor ${m.model ? `(${m.model})` : ""}`
            : `${slot ? `${slot.code} · ${slot.name}` : `Slot ${m.slot_id}`} ${m.model ? `(${m.model})` : ""}`;
        const sources = Array.isArray(m.sources) ? m.sources : [];
        const sourcesHtml = sources.length
          ? `<div class="chat-sources-strip">${sources
              .map(
                (src, idx) =>
                  `<a class="chat-source-link" href="${escapeHtml(src.url || "#")}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(src.title || src.url || "")}">[${idx + 1}] ${escapeHtml(src.title || src.url || "Fuente")}</a>`
              )
              .join("")}</div>`
          : "";
        return `
          <article class="chat-bubble ${isUser ? "is-user" : ""} ${isSupervisor ? "is-supervisor" : ""}">
            <div class="chat-bubble-meta">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="color:${isUser ? "inherit" : "var(--accent-2)"};">${escapeHtml(header)}</strong>
                ${m.cognitive_mode ? `<span class="status-pill status-idle">${escapeHtml(m.cognitive_mode)}</span>` : ""}
                ${sources.length ? `<span class="status-pill status-done">Web · ${sources.length} fuentes</span>` : ""}
                ${m.learned_id ? `<span class="status-pill status-running">Memoria A-MEM</span>` : ""}
              </div>
              <div class="chat-bubble-actions">
                <span>${new Date((m.created_at || 0) * 1000).toLocaleTimeString()}</span>
                ${!isUser ? `<button class="btn btn-sm btn-ghost" type="button" data-learn-msg="${escapeHtml(m.id)}" style="padding:2px 8px;font-size:11px;">Guardar conocimiento</button>` : ""}
                ${!isUser ? `<button class="btn btn-sm btn-ghost" type="button" data-pin-msg="${escapeHtml(m.id)}" style="padding:2px 8px;font-size:11px;">Fijar en DECISIONS.md</button>` : ""}
              </div>
            </div>
            <div class="chat-bubble-body">${renderMarkdown(m.content || "")}</div>
            ${sourcesHtml}
          </article>`;
      })
      .join("");

    const liveHtml = runningSlots
      .map((s) => {
        const rt = s.runtime || {};
        const events = rt.events || [];
        const assistantText = events
          .filter((e) => e.kind === "assistant")
          .map((e) => e.text || "")
          .join("");
        const lastTool = [...events].reverse().find((e) => e.kind === "tool");
        return `
          <article class="chat-bubble" data-live-chat-slot="${s.id}" style="border-style:dashed;">
            <div class="chat-bubble-meta">
              <strong style="color:var(--accent-2);">${escapeHtml(s.code)} · ${escapeHtml(s.name)} (${escapeHtml(rt.active_model || "auto")})</strong>
              <span class="status-pill status-running">Respondiendo en vivo...</span>
            </div>
            ${lastTool ? `<div class="chat-live-status" data-live-chat-tool="${s.id}">${escapeHtml(lastTool.text || "")}</div>` : `<div class="chat-live-status" data-live-chat-tool="${s.id}" style="display:none;"></div>`}
            <div class="chat-bubble-body" data-live-chat-body="${s.id}">${assistantText ? renderMarkdown(assistantText) : "<p>Pensando...</p>"}</div>
          </article>`;
      })
      .join("");

    const supTypingHtml = state.data.antigravity_bridge?.supervisor_typing
      ? `
          <article class="chat-bubble is-supervisor" style="border-style:dashed;">
            <div class="chat-bubble-meta">
              <strong style="color:var(--accent-2);">UNIT-00 · Antigravity Supervisor (Agente en vivo)</strong>
              <span class="status-pill status-running">Leyendo debate y respondiendo...</span>
            </div>
            <div class="chat-bubble-body"><p>Analizando el hilo de la sala de debate...</p></div>
          </article>`
      : "";

    els.chatFeed.innerHTML = savedHtml + liveHtml + supTypingHtml;
    els.chatFeed.scrollTop = els.chatFeed.scrollHeight;

    els.chatFeed.querySelectorAll("[data-pin-msg]").forEach((b) => {
      b.addEventListener("click", async () => {
        const msg = msgs.find((x) => x.id === b.dataset.pinMsg);
        if (!msg) return;
        await api("/api/chat/pin-decision", {
          method: "POST",
          body: JSON.stringify({ title: `Slot ${msg.slot_id || "?"} (${msg.model || "auto"})`, content: msg.content }),
        });
        showToast("Guardado en DECISIONS.md del proyecto");
      });
    });

    els.chatFeed.querySelectorAll("[data-learn-msg]").forEach((b) => {
      b.addEventListener("click", async () => {
        const msg = msgs.find((x) => x.id === b.dataset.learnMsg);
        if (!msg) return;
        const firstLine = (msg.content || "").split("\n")[0].replace(/[#*`]/g, "").trim().slice(0, 90) || "Conocimiento de chat";
        await api("/api/knowledge", {
          method: "POST",
          body: JSON.stringify({
            topic: firstLine,
            summary: msg.content,
            sources: msg.sources || [],
            tags: "chat,fairy",
            origin: "user-pin",
          }),
        });
        showToast("Guardado en Cerebro de Fairy (KNOWLEDGE.md)");
      });
    });
  }

  function renderAll() {
    if (!state.data) return;
    applyTheme(state.data.config?.theme, state.data.eter_theme, state.data.config?.custom_theme);
    renderProjectsAndDocs();
    renderTelemetry();
    renderMiniRoster();
    renderSquad();
    renderFocus();
    renderMissionComposer();
    renderKanban();
    renderChat();
    renderKnowledge();
    renderCompare();
    renderHistory();
  }

  function switchView(view) {
    state.view = view;
    els.pageHeading.textContent = HEADINGS[view] || ".eter Swarm";
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("is-active", b.dataset.view === view));
    document.querySelectorAll(".view-panel").forEach((p) => p.classList.toggle("is-visible", p.id === `view-${view}`));
    if (view === "compare") refreshDiffs();
    if (view === "focus") refreshFocusDiff();
  }

  function connectWs() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    state.ws = ws;
    ws.onopen = () => (els.statWs.textContent = "En vivo");
    ws.onclose = () => {
      els.statWs.textContent = "Reconectando";
      setTimeout(connectWs, 1500);
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "state") {
        state.data = msg.state;
        renderAll();
      } else if (msg.type === "slot_update" && state.data) {
        const slot = state.data.slots.find((s) => s.id === msg.slot.slot_id);
        if (slot) {
          slot.runtime = msg.slot;
          renderTelemetry();
          renderMiniRoster();
          renderSquad();
          if (state.view === "chat") renderChat();
          if (state.view === "focus" && state.focusSlotId === msg.slot.slot_id) refreshFocusDiff();
          if (state.view === "compare") refreshDiffs();
        }
      } else if (msg.type === "slot_event" && state.data) {
        const slot = state.data.slots.find((s) => s.id === msg.slot_id);
        if (slot) {
          slot.runtime.events = slot.runtime.events || [];
          slot.runtime.events.push(msg.event);
          if (state.view === "chat") {
            if (msg.event.kind === "tool") {
              const liveTool = document.querySelector(`[data-live-chat-tool="${msg.slot_id}"]`);
              if (liveTool) {
                liveTool.textContent = msg.event.text || "";
                liveTool.style.display = "block";
              }
            }
            if (msg.event.kind === "assistant") {
              const liveBody = document.querySelector(`[data-live-chat-body="${msg.slot_id}"]`);
              if (liveBody) {
                const allTxt = slot.runtime.events
                  .filter((e) => e.kind === "assistant")
                  .map((e) => e.text || "")
                  .join("");
                liveBody.innerHTML = allTxt ? renderMarkdown(allTxt) : "<p>Pensando...</p>";
                if (els.chatFeed) els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
              }
            }
          }
          const targets = [document.querySelector(`[data-console-slot="${msg.slot_id}"]`)];
          if (state.view === "focus" && state.focusSlotId === msg.slot_id && state.focusTab === "stream") {
            targets.push(document.getElementById("focusStreamBox"));
          }
          targets.filter(Boolean).forEach((box) => {
            const line = document.createElement("div");
            line.className = `log-line kind-${msg.event.kind || "event"}`;
            line.textContent = msg.event.text || "";
            box.appendChild(line);
            box.scrollTop = box.scrollHeight;
          });
        }
      }
    };
  }

  // Static listeners
  document.querySelectorAll(".nav-btn").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
  document.querySelectorAll(".mode-btn").forEach((b) => {
    b.addEventListener("click", () => {
      state.missionMode = b.dataset.mode;
      document.querySelectorAll(".mode-btn").forEach((x) => x.classList.toggle("is-active", x === b));
      renderMissionComposer();
    });
  });

  els.themeSelect.addEventListener("change", async () => {
    const theme = els.themeSelect.value;
    applyTheme(theme, state.data?.eter_theme);
    await api("/api/settings", { method: "POST", body: JSON.stringify({ theme }) });
    showToast(`Tema aplicado: ${els.themeSelect.selectedOptions[0].text}`);
  });

  document.getElementById("saveCwdBtn").addEventListener("click", async () => {
    const default_cwd = els.defaultCwdInput.value.trim();
    const rawGates = els.qualityGatesInput ? els.qualityGatesInput.value : "";
    const quality_gates = rawGates.split(";").map((x) => x.trim()).filter(Boolean);
    await api("/api/settings", { method: "POST", body: JSON.stringify({ default_cwd: default_cwd || undefined, quality_gates }) });
    if (default_cwd) {
      els.missionCwd.value = default_cwd;
      els.pipeCwd.value = default_cwd;
    }
    showToast("Directorio y Quality Gates guardados");
  });

  document.getElementById("unloadVramBtn").addEventListener("click", async () => {
    const r = await api("/api/ollama/unload", { method: "POST" });
    showToast(r.message || "VRAM liberada");
  });

  document.getElementById("refreshAuthBtn").addEventListener("click", async () => {
    showToast("Verificando 5 cuentas Codex...");
    await api("/api/auth/refresh", { method: "POST" });
    showToast("Estado de cuentas actualizado");
  });

  document.getElementById("stopAllBtn").addEventListener("click", async () => {
    await api("/api/stop-all", { method: "POST" });
    showToast("Todas las unidades detenidas");
  });

  document.getElementById("refreshDiffsBtn").addEventListener("click", refreshDiffs);
  document.getElementById("focusRefreshDiffBtn").addEventListener("click", refreshFocusDiff);
  document.getElementById("focusBackGridBtn").addEventListener("click", () => switchView("squad"));

  // Image dropzone + Ctrl+V paste
  document.getElementById("missionPickImgBtn").addEventListener("click", () => els.missionFileInput.click());
  els.missionFileInput.addEventListener("change", (e) => handleFiles(e.target.files));
  els.missionDropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    els.missionDropzone.classList.add("is-dragover");
  });
  els.missionDropzone.addEventListener("dragleave", () => els.missionDropzone.classList.remove("is-dragover"));
  els.missionDropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    els.missionDropzone.classList.remove("is-dragover");
    handleFiles(e.dataTransfer.files);
  });
  document.addEventListener("paste", (e) => {
    if (state.view !== "mission") return;
    const files = Array.from(e.clipboardData?.items || [])
      .filter((i) => i.type.startsWith("image/"))
      .map((i) => i.getAsFile())
      .filter(Boolean);
    if (files.length) handleFiles(files);
  });

  document.getElementById("launchMissionBtn").addEventListener("click", async () => {
    const slots = Array.from(state.selectedSlots).sort((a, b) => a - b);
    if (!slots.length) return showToast("Selecciona al menos un slot");
    const per_slot_prompts = {};
    if (state.missionMode === "team") {
      document.querySelectorAll("[data-team-prompt]").forEach((ta) => {
        if (ta.value.trim()) per_slot_prompts[ta.dataset.teamPrompt] = ta.value.trim();
      });
    }
    try {
      const r = await api("/api/missions", {
        method: "POST",
        body: JSON.stringify({
          title: els.missionTitle.value.trim() || "Misión Swarm",
          mode: state.missionMode,
          cwd: els.missionCwd.value.trim() || state.data?.config?.default_cwd,
          use_worktree: els.missionWorktree.checked,
          auto_route: true,
          images: state.missionImages.map((i) => i.path),
          slots,
          prompt: els.missionPrompt.value.trim(),
          per_slot_prompts,
        }),
      });
      state.missionImages = [];
      renderMissionImages();
      showToast(`Misión ${r.mission_id} lanzada en ${r.launched.length} slots`);
      switchView("squad");
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("addKanbanBtn").addEventListener("click", async () => {
    const title = els.kbTitle.value.trim();
    const prompt = els.kbPrompt.value.trim();
    if (!title || !prompt) return showToast("Completa título e instrucción");
    await api("/api/kanban", {
      method: "POST",
      body: JSON.stringify({
        title,
        prompt,
        slot_id: Number(els.kbSlot.value),
        depends_on: els.kbDepends ? els.kbDepends.value : "",
        cwd: els.pipeCwd.value.trim() || state.data?.active_project?.cwd || state.data?.config?.default_cwd,
        use_worktree: els.kbWorktree.value === "1",
      }),
    });
    els.kbTitle.value = "";
    els.kbPrompt.value = "";
    showToast("Tarjeta añadida a la cola");
  });

  document.getElementById("runDagBtn").addEventListener("click", async () => {
    const r = await api("/api/kanban/run-ready", { method: "POST" });
    showToast(`DAG: ${r.launched.length} lanzada(s), ${r.skipped.length} omitida(s)`);
  });

  els.projectSelect.addEventListener("change", async () => {
    const pid = els.projectSelect.value;
    const r = await api(`/api/projects/${pid}/select`, { method: "POST" });
    els.defaultCwdInput.value = r.active.cwd;
    els.missionCwd.value = r.active.cwd;
    els.pipeCwd.value = r.active.cwd;
    els.qualityGatesInput.value = (r.active.quality_gates || []).join(" ; ");
    showToast(`Proyecto activo: ${r.active.name}`);
  });

  document.getElementById("newProjectBtn").addEventListener("click", async () => {
    const name = window.prompt("Nombre del nuevo proyecto:");
    if (!name || !name.trim()) return;
    const cwd = window.prompt("Ruta del repositorio/carpeta:", state.data?.active_project?.cwd || "/home/eter");
    if (!cwd || !cwd.trim()) return;
    try {
      const p = await api("/api/projects", {
        method: "POST",
        body: JSON.stringify({ name: name.trim(), cwd: cwd.trim() }),
      });
      els.defaultCwdInput.value = p.cwd;
      els.missionCwd.value = p.cwd;
      els.pipeCwd.value = p.cwd;
      showToast(`Proyecto creado: ${p.name}`);
    } catch (err) {
      showToast(err.message);
    }
  });

  document.querySelectorAll("#docTabs [data-doc]").forEach((b) => {
    b.addEventListener("click", () => {
      state.activeDoc = b.dataset.doc;
      els.docEditor.value = (state.data?.docs || {})[state.activeDoc] || "";
      document.querySelectorAll("#docTabs [data-doc]").forEach((x) => x.classList.toggle("is-selected", x === b));
    });
  });

  document.getElementById("saveDocBtn").addEventListener("click", async () => {
    try {
      await api("/api/docs", {
        method: "POST",
        body: JSON.stringify({ doc_name: state.activeDoc, content: els.docEditor.value }),
      });
      showToast(`${state.activeDoc} guardado`);
    } catch (err) {
      showToast(err.message);
    }
  });

  els.injectContextToggle.addEventListener("change", async () => {
    const pid = state.data?.active_project?.id;
    if (!pid) return;
    await api(`/api/projects/${pid}`, {
      method: "PATCH",
      body: JSON.stringify({ inject_context: els.injectContextToggle.checked }),
    });
    showToast(els.injectContextToggle.checked ? "Memoria inyectada a las 6 unidades" : "Inyección de memoria pausada");
  });

  // Phase 3+: Chat Estudio, @mention Debate Room & Fairy Brain listeners
  const mentionState = { open: false, items: [], index: 0, start: 0, end: 0 };

  function buildMentionCatalog() {
    const bridge = state.data?.antigravity_bridge || {};
    const agStatus = bridge.listener_active
      ? "En escucha · 0% CPU"
      : bridge.gemini_api_configured
        ? "Gemini Live"
        : "Buzón MCP";
    const list = [
      { tag: "@antigravity", name: "UNIT-00 · Antigravity", desc: `Supervisor (${agStatus})` },
      { tag: "@fairy", name: "UNIT-06 · Fairy Local", desc: "RTX 3050 · Web + Deep Research ($0)" },
      { tag: "@astra", name: "UNIT-01 · Astra Prime", desc: "Arquitecto & Planificación" },
      { tag: "@silver", name: "UNIT-03 · Silver Core", desc: "Backend & Refactorización" },
      { tag: "@stelle", name: "UNIT-04 · Stelle QA", desc: "Testing & Auditoría" },
      { tag: "@blade", name: "UNIT-05 · Blade Runner", desc: "Docs & Tareas Batch" },
      { tag: "@hoshimi", name: "UNIT-02 · Hoshimi UI", desc: "Descanso laboral (cuota baja)" },
      { tag: "@todos", name: "Consejo de Debate", desc: "Antigravity + Astra + Silver + Stelle + Fairy" },
    ];
    return list;
  }

  function closeMentionPopup() {
    mentionState.open = false;
    if (els.mentionPopup) els.mentionPopup.hidden = true;
  }

  function applyMentionSelection(tag) {
    const val = els.chatInput.value;
    const before = val.slice(0, mentionState.start);
    const after = val.slice(mentionState.end);
    els.chatInput.value = `${before}${tag} ${after}`;
    const pos = before.length + tag.length + 1;
    els.chatInput.setSelectionRange(pos, pos);
    els.chatInput.focus();
    autoResizeChatInput();
    closeMentionPopup();
  }

  function renderMentionPopup() {
    if (!els.mentionPopup) return;
    if (!mentionState.open || !mentionState.items.length) {
      els.mentionPopup.hidden = true;
      return;
    }
    els.mentionPopup.innerHTML = mentionState.items
      .map(
        (item, idx) => `
          <button class="mention-option ${idx === mentionState.index ? "is-active" : ""}" type="button" data-pick-mention="${escapeHtml(item.tag)}">
            <span><span class="mention-option-tag">${escapeHtml(item.tag)}</span> · ${escapeHtml(item.name)}</span>
            <span class="mention-option-desc">${escapeHtml(item.desc)}</span>
          </button>`
      )
      .join("");
    els.mentionPopup.hidden = false;
    els.mentionPopup.querySelectorAll("[data-pick-mention]").forEach((btn) => {
      btn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        applyMentionSelection(btn.dataset.pickMention);
      });
    });
  }

  function updateMentionAutocomplete() {
    if (!els.chatInput || !els.mentionPopup) return;
    const pos = els.chatInput.selectionStart || 0;
    const beforeCursor = els.chatInput.value.slice(0, pos);
    const m = beforeCursor.match(/(?:^|\s)(@[a-zA-Z0-9_-]*)$/);
    if (!m) {
      closeMentionPopup();
      return;
    }
    const query = m[1].toLowerCase();
    const start = pos - m[1].length;
    const items = buildMentionCatalog().filter(
      (it) => it.tag.toLowerCase().startsWith(query) || it.name.toLowerCase().includes(query.slice(1))
    );
    if (!items.length) {
      closeMentionPopup();
      return;
    }
    mentionState.open = true;
    mentionState.items = items;
    mentionState.index = Math.min(mentionState.index, items.length - 1);
    mentionState.start = start;
    mentionState.end = pos;
    renderMentionPopup();
  }

  function autoResizeChatInput() {
    if (!els.chatInput) return;
    els.chatInput.style.height = "auto";
    els.chatInput.style.height = `${Math.min(180, Math.max(54, els.chatInput.scrollHeight))}px`;
  }

  async function sendStudioChat() {
    closeMentionPopup();
    const message = els.chatInput.value.trim();
    if (!message) return;
    const slots = els.chatTargetSelect.value
      .split(",")
      .map((n) => Number(n.trim()))
      .filter((n) => !Number.isNaN(n));
    const web_mode = els.chatWebMode ? els.chatWebMode.value : "auto";
    const cognitive_mode = els.chatCognitiveMode ? els.chatCognitiveMode.value : "auto";
    const auto_learn = els.chatAutoLearnChk ? Boolean(els.chatAutoLearnChk.checked) : true;
    els.chatInput.value = "";
    autoResizeChatInput();
    try {
      const res = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          message,
          slots,
          resume: Boolean(els.chatResumeChk && els.chatResumeChk.checked),
          web_mode,
          cognitive_mode,
          auto_learn,
        }),
      });
      if (res.note_only) {
        showToast("Publicado en la sala · Etiqueta con @fairy, @antigravity, @astra o @todos para que respondan");
      } else {
        const count = (res.launched || []).length;
        showToast(count > 1 ? `Debate lanzado a ${count} agentes en paralelo` : "Mensaje enviado");
      }
    } catch (err) {
      showToast(err.message);
    }
  }
  document.getElementById("chatSendBtn").addEventListener("click", sendStudioChat);
  els.chatInput.addEventListener("input", () => {
    autoResizeChatInput();
    updateMentionAutocomplete();
  });
  els.chatInput.addEventListener("click", updateMentionAutocomplete);
  els.chatInput.addEventListener("blur", () => setTimeout(closeMentionPopup, 140));
  els.chatInput.addEventListener("keydown", (e) => {
    if (mentionState.open) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        mentionState.index = (mentionState.index + 1) % mentionState.items.length;
        renderMentionPopup();
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        mentionState.index = (mentionState.index - 1 + mentionState.items.length) % mentionState.items.length;
        renderMentionPopup();
        return;
      }
      if (e.key === "Tab" || e.key === "Enter") {
        e.preventDefault();
        const picked = mentionState.items[mentionState.index];
        if (picked) applyMentionSelection(picked.tag);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        closeMentionPopup();
        return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendStudioChat();
    }
  });
  document.querySelectorAll("[data-insert-mention]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tag = btn.dataset.insertMention || "";
      const cur = els.chatInput.value;
      const sep = cur && !cur.endsWith(" ") ? " " : "";
      els.chatInput.value = cur + sep + tag;
      els.chatInput.focus();
      autoResizeChatInput();
    });
  });
  document.querySelectorAll("[data-insert-cmd]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const prefix = btn.dataset.insertCmd || "";
      if (!els.chatInput.value.startsWith(prefix)) {
        els.chatInput.value = prefix + els.chatInput.value;
      }
      els.chatInput.focus();
      autoResizeChatInput();
    });
  });
  document.getElementById("clearChatBtn").addEventListener("click", async () => {
    await api("/api/chat", { method: "DELETE" });
    showToast("Chat del proyecto limpiado");
  });

  async function runLearnTopic() {
    const topic = (els.learnTopicInput?.value || "").trim();
    if (!topic) return showToast("Escribe un tema para que Fairy investigue");
    const btn = els.learnTopicBtn;
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Buscando...";
    }
    try {
      await api("/api/knowledge/learn", { method: "POST", body: JSON.stringify({ topic }) });
      els.learnTopicInput.value = "";
      showToast(`Fairy actualizó su conocimiento sobre "${topic}"`);
    } catch (err) {
      showToast(err.message);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Aprender";
      }
    }
  }
  if (els.learnTopicBtn) els.learnTopicBtn.addEventListener("click", runLearnTopic);
  if (els.learnTopicInput) {
    els.learnTopicInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) {
        e.preventDefault();
        runLearnTopic();
      }
    });
  }
  if (els.openKnowledgeDocBtn) {
    els.openKnowledgeDocBtn.addEventListener("click", () => {
      state.activeDoc = "KNOWLEDGE.md";
      switchView("docs");
      renderProjectsAndDocs();
    });
  }
  if (els.saveGeminiKeyBtn) {
    els.saveGeminiKeyBtn.addEventListener("click", async () => {
      await api("/api/supervisor/gemini-key", {
        method: "POST",
        body: JSON.stringify({
          api_key: (els.geminiApiKeyInput?.value || "").trim(),
          model: els.geminiModelSelect ? els.geminiModelSelect.value : "gemini-2.5-flash",
        }),
      });
      if (els.geminiApiKeyInput) els.geminiApiKeyInput.value = "";
      showToast("Puente Antigravity actualizado");
    });
  }

  // Phase 3: Theme Studio listeners
  const tsAccent = document.getElementById("tsAccent");
  const tsAccent2 = document.getElementById("tsAccent2");
  const tsBgCanvas = document.getElementById("tsBgCanvas");
  const tsRadius = document.getElementById("tsRadius");
  const tsScrim = document.getElementById("tsScrim");
  function gatherStudioOverrides() {
    return {
      accent: tsAccent.value,
      accent2: tsAccent2.value,
      bgCanvas: tsBgCanvas.value,
      radiusPanel: tsRadius.value,
      scrimOpacity: tsScrim.value,
    };
  }
  [tsAccent, tsAccent2, tsBgCanvas, tsRadius, tsScrim].forEach((inp) => {
    inp.addEventListener("input", () => {
      document.getElementById("tsRadiusVal").textContent = tsRadius.value;
      document.getElementById("tsScrimVal").textContent = tsScrim.value;
      applyTheme(state.data?.config?.theme, state.data?.eter_theme, gatherStudioOverrides());
    });
  });
  document.getElementById("saveThemeStudioBtn").addEventListener("click", async () => {
    await api("/api/theme/custom", { method: "POST", body: JSON.stringify({ overrides: gatherStudioOverrides() }) });
    showToast("Overrides de tema guardados");
  });
  document.getElementById("resetThemeBtn").addEventListener("click", async () => {
    await api("/api/theme/custom", { method: "POST", body: JSON.stringify({ overrides: {} }) });
    showToast("Preset restaurado");
  });
  document.getElementById("exportThemeBtn").addEventListener("click", () => {
    const payload = JSON.stringify(
      { baseTheme: state.data?.config?.theme || "sekai-eter", overrides: gatherStudioOverrides() },
      null,
      2
    );
    navigator.clipboard?.writeText(payload).catch(() => {});
    window.prompt("Tema JSON (ya copiado al portapapeles):", payload);
  });
  document.getElementById("importThemeBtn").addEventListener("click", async () => {
    const raw = window.prompt("Pega el JSON de tema exportado:");
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw);
      if (parsed.baseTheme) await api("/api/settings", { method: "POST", body: JSON.stringify({ theme: parsed.baseTheme }) });
      await api("/api/theme/custom", { method: "POST", body: JSON.stringify({ overrides: parsed.overrides || {} }) });
      showToast("Tema JSON importado");
    } catch {
      showToast("JSON inválido");
    }
  });

  document.getElementById("launchPipeBtn").addEventListener("click", async () => {
    const goal = els.pipeGoal.value.trim();
    if (!goal) return showToast("Escribe el objetivo del pipeline");
    try {
      const p = await api("/api/pipeline", {
        method: "POST",
        body: JSON.stringify({
          title: els.pipeTitle.value.trim() || "Pipeline Swarm",
          goal,
          cwd: els.pipeCwd.value.trim() || state.data?.config?.default_cwd,
          planner_slot: Number(els.pipePlanner.value),
          builder_slot: Number(els.pipeBuilder.value),
          qa_slot: Number(els.pipeQa.value),
        }),
      });
      els.pipeGoal.value = "";
      showToast(`Pipeline ${p.id} iniciado (Plan → Worktree → QA)`);
    } catch (err) {
      showToast(err.message);
    }
  });

  connectWs();
})();
