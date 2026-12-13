(() => {
  const state = {
    data: null,
    ws: null,
    view: "squad",
    squadSubtab: "units",
    ocFilter: "",
    missionSubtab: "kanban",
    settingsSubtab: "identity",
    chatPinnedBottom: true,
    focusSlotId: 1,
    focusTab: "stream", // stream | final
    focusRightTab: "diff", // diff | preview
    previewMobile: false,
    activeDoc: "CONTEXTO_ETER.md",
    missionMode: "broadcast",
    selectedSlots: new Set([1, 3, 4, 5, 7]),
    missionImages: [], // { path, name, preview }
    chatImages: [], // { path, url, name }
    diffs: {},
  };

  function unitStatusDotClass(s) {
    const rt = s.runtime || {};
    const st = rt.status || "idle";
    const logged = Boolean(rt.auth?.logged_in);
    if (st === "running") return "is-running";
    if (st === "error" || st === "stopped") return "is-error";
    if (s.reserved || !logged) return "is-warn";
    return "is-ok";
  }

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
    brandTitle: document.getElementById("brandTitle"),
    brandSub: document.getElementById("brandSub"),
    projectCwdPreview: document.getElementById("projectCwdPreview"),
    quotasSummaryGrid: document.getElementById("quotasSummaryGrid"),
    ocModelsTbody: document.getElementById("ocModelsTbody"),
    ocQuotaSubtitle: document.getElementById("ocQuotaSubtitle"),
    ocBudgetSelect: document.getElementById("ocBudgetSelect"),
    ocModelSearchInput: document.getElementById("ocModelSearchInput"),
    chatFeed: document.getElementById("chatFeed"),
    chatJumpBottomBtn: document.getElementById("chatJumpBottomBtn"),
    chatInput: document.getElementById("chatInput"),
    chatComposerBox: document.getElementById("chatComposerBox"),
    chatImgStrip: document.getElementById("chatImgStrip"),
    chatFileInput: document.getElementById("chatFileInput"),
    chatAttachBtn: document.getElementById("chatAttachBtn"),
    chatQuickChips: document.getElementById("chatQuickChips"),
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
    fairyLibraryBox: document.getElementById("fairyLibraryBox"),
    libraryDocList: document.getElementById("libraryDocList"),
    libraryFileInput: document.getElementById("libraryFileInput"),
    libraryUploadBtn: document.getElementById("libraryUploadBtn"),
    brandAppName: document.getElementById("brandAppName"),
    brandAppSub: document.getElementById("brandAppSub"),
    brandUserName: document.getElementById("brandUserName"),
    brandSupName: document.getElementById("brandSupName"),
    brandSupHandle: document.getElementById("brandSupHandle"),
    saveBrandingBtn: document.getElementById("saveBrandingBtn"),
    identityUnitsGrid: document.getElementById("identityUnitsGrid"),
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
    chat: "Chat Estudio",
    squad: "Escuadrón",
    focus: "Foco Split",
    missions: "Misiones",
    mission: "Misiones",
    kanban: "Misiones",
    compare: "Misiones",
    docs: "Memoria",
    supervisor: "Ajustes",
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
    const slug = (rt.status === "running" ? rt.active_model : "") || slot.model || rt.active_model || slot.recommended?.model || "auto";
    const found = (slot.available_models || []).find((m) => m.slug === slug);
    const name = found ? found.display_name : slug;
    const eff = (rt.status === "running" ? rt.active_effort : "") || (slot.model ? slot.effort : slot.recommended?.effort) || slot.effort || "medium";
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
            <img class="img-chip-thumb" src="${img.preview}" alt="Captura adjunta ${idx + 1}">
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
        const q = s.quota || {};
        let rightText = q.plan === "opencode-go" ? "Go" : q.unlimited ? "∞" : q.available ? `${Math.round(q.primary_free ?? 0)}%` : statusLabel(st);
        let rightCls = "roster-meta mono-num";
        if (st === "running") {
          rightText = "Activo";
          rightCls += " is-running";
        } else if (s.reserved) {
          rightText = q.available ? `${Math.round(q.primary_free ?? 0)}%` : "Reserva";
          rightCls += " is-low";
        } else if (q.available && !q.unlimited && Number(q.primary_free ?? 100) < 20) {
          rightCls += " is-low";
        }
        const dotCls = unitStatusDotClass(s);
        return `
          <button class="roster-item" type="button" data-jump-slot="${s.id}" title="${escapeHtml(s.code)} · ${escapeHtml(dm.name)} (${escapeHtml(effortLabel(dm.effort))})">
            <span class="roster-left">
              <span class="slot-status-dot ${dotCls}" aria-hidden="true"></span>
              <span class="roster-name">${escapeHtml(s.name)}</span>
            </span>
            <span class="${rightCls}">${escapeHtml(rightText)}</span>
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
    if (els.projectCwdPreview) els.projectCwdPreview.textContent = defCwd || "~";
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
        const totals = s.totals || { runs: 0, input_tokens: 0, output_tokens: 0 };
        const totText = totals.runs
          ? `${totals.runs} corridas · ${(totals.input_tokens + totals.output_tokens).toLocaleString()} tok`
          : `Sin corridas`;
        const canResume = Boolean(rt.thread_id);
        const hasLogs = isRunning || (Array.isArray(rt.events) && rt.events.length > 0);
        const q = s.quota || {};
        const qFree = q.unlimited ? 100 : (q.available ? Number(q.primary_free ?? 100) : null);
        const dotCls = unitStatusDotClass(s);
        const statusText = s.reserved && !isRunning ? "Reserva" : !logged ? "Sin login" : statusLabel(st);
        const quotaInlineHtml = q.available
          ? `<div class="quota-inline mono-num" title="${q.plan === "opencode-go" ? "Suscripción OpenCode Go · cuota independiente" : q.unlimited ? "Ejecución local sin costo" : `Ventana 5h: ${Math.round(qFree)}% libre · Ventana 7d: ${Math.round(q.secondary_free ?? 0)}% libre`}">
              <span>${q.plan === "opencode-go" ? "OpenCode Go" : q.unlimited ? "Local · ∞" : `5h ${Math.round(qFree)}%`}</span>
              ${
                q.unlimited
                  ? ""
                  : `<span class="quota-inline-bar" aria-hidden="true"><span class="quota-inline-fill ${qFree < 20 ? "is-low" : ""}" style="width:${Math.max(4, Math.min(100, qFree))}%"></span></span>
                     <span style="color:var(--text-muted);">7d ${Math.round(q.secondary_free ?? 0)}%</span>`
              }
            </div>`
          : "";

        return `
          <article class="slot-card" data-slot="${s.id}">
            <div class="slot-head">
              <div class="slot-id-group">
                <div class="slot-code-row">
                  <span class="slot-status-dot ${dotCls}" aria-hidden="true"></span>
                  <h3 class="slot-name">${escapeHtml(s.name)}</h3>
                  <span class="quiet-meta mono-num">@${escapeHtml(s.handle || `unit${s.id}`)}</span>
                  ${s.id === 1 ? `<span class="quiet-meta">· Líder</span>` : ""}
                  ${s.reserved ? `<span class="quiet-meta" style="color:var(--warn);">· Reserva</span>` : ""}
                  ${isRunning ? `<span class="quiet-meta" style="color:var(--accent);">· Activo</span>` : ""}
                </div>
                <p class="slot-role">${escapeHtml(s.role)}</p>
              </div>
              <div class="slot-head-actions">
                ${quotaInlineHtml}
                ${!logged ? `<button class="btn btn-sm" type="button" data-login-slot="${s.id}">Login</button>` : ""}
                <button class="btn btn-sm btn-ghost" type="button" data-focus-slot="${s.id}">Foco</button>
              </div>
            </div>

            ${
              s.provider === "opencode"
                ? `<div class="slot-quick-model-row">
                    <select class="field-select slot-quick-model-select" data-quick-model-slot="${s.id}" aria-label="Modelo activo de OpenCode Go">
                      ${buildModelOptions(s)}
                    </select>
                    <button class="btn btn-sm btn-ghost" type="button" data-open-quotas="1">Cuotas</button>
                  </div>`
                : ""
            }

            <div class="slot-prompt-bar">
              <input class="field-input" type="text" data-prompt-slot="${s.id}" placeholder="Instrucción directa a ${escapeHtml(s.name)}">
              ${
                canResume
                  ? `<label class="chat-opt-check" title="Continuar sesión anterior (${escapeHtml(rt.thread_id)})">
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

            <div class="slot-console ${hasLogs ? "" : "slot-console-empty"}" data-console-slot="${s.id}">
              ${hasLogs ? renderConsoleLines(rt.events) : ""}
            </div>

            <details class="slot-more-details">
              <summary class="slot-more-summary mono-num">
                <span>${escapeHtml(dm.name)} · ${escapeHtml(effortLabel(dm.effort))} · ${totText}${rt.worktree_branch ? ` · ${escapeHtml(rt.worktree_branch)}` : ""}</span>
                <span>Ajustar</span>
              </summary>
              <div class="slot-more-body">
                <div class="slot-config-grid">
                  <label class="field">
                    <span class="field-label">Modelo</span>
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
                <div class="slot-config-actions">
                  <span class="quiet-meta mono-num">${escapeHtml(s.code)} · ${escapeHtml(statusText)}</span>
                  <div class="inline-actions">
                    ${s.model ? `<button class="btn btn-sm btn-ghost" type="button" data-auto-slot="${s.id}">Auto</button>` : ""}
                    <button class="btn btn-sm btn-ghost" type="button" data-toggle-reserve="${s.id}" data-reserved="${s.reserved ? "1" : "0"}">
                      ${s.reserved ? "Activar" : "Reservar"}
                    </button>
                    <button class="btn btn-sm btn-ghost" type="button" data-login-slot="${s.id}">Login</button>
                  </div>
                </div>
              </div>
            </details>
          </article>`;
      })
      .join("");

    els.squadGrid.querySelectorAll("[data-focus-slot]").forEach((btn) => {
      btn.addEventListener("click", () => openFocusSlot(Number(btn.dataset.focusSlot)));
    });

    els.squadGrid.querySelectorAll("[data-open-quotas]").forEach((btn) => {
      btn.addEventListener("click", () => switchSquadSubtab("quotas"));
    });

    els.squadGrid.querySelectorAll("[data-quick-model-slot]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        const sid = sel.dataset.quickModelSlot;
        await api(`/api/slots/${sid}`, { method: "PATCH", body: JSON.stringify({ model: sel.value }) });
        showToast(`Modelo de OpenCode Go cambiado`);
      });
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
            <span class="slot-status-dot ${unitStatusDotClass(s)}" aria-hidden="true"></span>
            ${escapeHtml(s.name)} · ${escapeHtml(dm.name)}${s.reserved ? " (Reserva)" : ""}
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
                <span class="slot-code mono-num">${escapeHtml(s.code)}</span>
                <strong style="margin-left:6px;">${escapeHtml(s.name)}</strong>
                <span class="quiet-meta mono-num" style="margin-left:8px;">${escapeHtml(dm.name)} · ${escapeHtml(effortLabel(dm.effort))}</span>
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
            <span class="slot-status-dot ${unitStatusDotClass(s)}" aria-hidden="true"></span>
            ${escapeHtml(s.name)} (${escapeHtml(dm.name)})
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
          <div class="slot-id-group">
            <div class="slot-code-row">
              <span class="slot-status-dot ${unitStatusDotClass(s)}" aria-hidden="true"></span>
              <h3 class="slot-name">${escapeHtml(s.name)}</h3>
              <span class="quiet-meta mono-num">${escapeHtml(s.code)} · ${escapeHtml(dm.name)} (${escapeHtml(effortLabel(dm.effort))})</span>
            </div>
            <p class="slot-role">${escapeHtml(s.role)}</p>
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
      const dynHandles = new Set([
        "antigravity", "supervisor", "agy", "astra", "hoshimi", "silver", "sol",
        "stelle", "qa", "blade", "fairy", "local", "opencode", "go", "todos", "all", "consejo", "debate",
      ]);
      const supH = (state.data?.config?.branding?.supervisor_handle || "").replace(/^@+/, "").trim();
      if (supH) dynHandles.add(supH.toLowerCase());
      (state.data?.slots || []).forEach((sl) => {
        const h = (sl.handle || "").replace(/^@+/, "").trim();
        if (h) dynHandles.add(h.toLowerCase());
      });
      const escRx = (v) => v.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const mentionRe = new RegExp(
        `(^|[\\s(>])(@(?:${Array.from(dynHandles).map(escRx).join("|")}|unit-?0?[0-7]))\\b`,
        "gi"
      );
      s = s.replace(mentionRe, '$1<span class="mention-tag">$2</span>');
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
      const b = state.data.config?.branding || {};
      const supName = b.supervisor_name || "Antigravity";
      const supHandle = (b.supervisor_handle || "antigravity").replace(/^@+/, "");
      const agTitle = document.getElementById("agBridgeTitle");
      if (agTitle) agTitle.textContent = `UNIT-00 · ${supName}`;
      els.agBridgeDetail.innerHTML = bridge.listener_active
        ? `Agente ${escapeHtml(supName)} activo en reposo (0% CPU). Etiquétame con <code>@${escapeHtml(supHandle)}</code> y respondo al instante.`
        : bridge.gemini_api_configured
          ? `Supervisor ${escapeHtml(supName)} responde 24/7 en Chat Estudio + MCP global activo.`
          : `Usa <code>@${escapeHtml(supHandle)}</code> para enviar a mi buzón MCP o activar escucha en vivo.`;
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

    // Render artisanal PDF / MD / TXT library docs
    if (els.libraryDocList) {
      const ldocs = state.data.library_docs || [];
      if (!ldocs.length) {
        els.libraryDocList.innerHTML = `<div class="quiet-meta">Arrastra o sube PDFs / notas para que Fairy los cite por página.</div>`;
      } else {
        els.libraryDocList.innerHTML = ldocs
          .map(
            (d) => `
              <div class="library-doc-row">
                <div class="library-doc-info">
                  <span class="library-doc-name" title="${escapeHtml(d.name)}">${escapeHtml(d.name)}</span>
                  <span class="library-doc-meta mono-num">${d.pages} pág · ${d.chunks} bloques</span>
                </div>
                <button class="btn btn-sm btn-ghost" type="button" data-del-lib="${escapeHtml(d.id)}" aria-label="Eliminar documento" style="padding:1px 7px;font-size:11px;">×</button>
              </div>`
          )
          .join("");
        els.libraryDocList.querySelectorAll("[data-del-lib]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            await api(`/api/library/${btn.dataset.delLib}`, { method: "DELETE" });
            showToast("Documento eliminado de la biblioteca");
          });
        });
      }
    }
  }

  function renderBranding() {
    if (!state.data) return;
    const b = state.data.config?.branding || {};
    const appName = b.app_name || ".eter Swarm";
    const appSub = b.app_subtitle || "Supervisor · 5 Cloud + 1 Local";
    const userName = b.user_name || "Eter";
    const supName = b.supervisor_name || "Antigravity";
    const supHandle = b.supervisor_handle || "antigravity";

    if (els.brandTitle) els.brandTitle.textContent = appName;
    if (els.brandSub) els.brandSub.textContent = appSub;
    document.title = `${appName} — Mission Control`;

    // Sync quick @mention chips in Chat Estudio with current custom handles
    document.querySelectorAll("[data-quick-slot]").forEach((btn) => {
      const qsid = Number(btn.dataset.quickSlot);
      let handle = supHandle.replace(/^@+/, "");
      if (qsid > 0) {
        const sl = (state.data.slots || []).find((x) => x.id === qsid);
        if (sl) handle = (sl.handle || `unit${sl.id}`).replace(/^@+/, "");
      }
      if (handle) {
        btn.dataset.insertMention = `@${handle} `;
        btn.textContent = `@${handle}`;
      }
    });

    // Populate Identity form only when inputs aren't actively being edited
    const fill = (el, val) => {
      if (el && document.activeElement !== el) el.value = val;
    };
    fill(els.brandAppName, appName);
    fill(els.brandAppSub, appSub);
    fill(els.brandUserName, userName);
    fill(els.brandSupName, supName);
    fill(els.brandSupHandle, supHandle);

    // Update Chat Estudio target selector labels dynamically with custom names
    if (els.chatTargetSelect && document.activeElement !== els.chatTargetSelect) {
      const curVal = els.chatTargetSelect.value || "-1";
      const slots = state.data.slots || [];
      const opts = [
        `<option value="-1">Sala de Debate (Todos · usa @)</option>`,
        `<option value="0">Directo: UNIT-00 · ${escapeHtml(supName)} (Supervisor)</option>`,
        ...slots.map((s) => `<option value="${s.id}">Directo: ${escapeHtml(s.code)} · ${escapeHtml(s.name)} (@${escapeHtml(s.handle || `unit${s.id}`)})</option>`),
        `<option value="1,3,7">Comparar ×3 (UNIT-01 + UNIT-03 + OpenCode Go)</option>`,
        `<option value="0,1,3,4,6,7">Consejo Completo (@todos)</option>`,
      ];
      els.chatTargetSelect.innerHTML = opts.join("");
      els.chatTargetSelect.value = curVal;
    }

    // Render 6-unit rename table inside Supervisor view when not typing in it
    if (els.identityUnitsGrid && !els.identityUnitsGrid.contains(document.activeElement)) {
      els.identityUnitsGrid.innerHTML = (state.data.slots || [])
        .map(
          (s) => `
            <div class="identity-unit-row">
              <strong class="mono-num" style="font-size:12px;">${escapeHtml(s.code)}</strong>
              <input class="field-input" type="text" data-id-name="${s.id}" value="${escapeHtml(s.name)}" placeholder="Nombre" aria-label="Nombre de ${escapeHtml(s.code)}">
              <input class="field-input mono-num" type="text" data-id-handle="${s.id}" value="@${escapeHtml(s.handle || `unit${s.id}`)}" placeholder="@alias" aria-label="Alias de ${escapeHtml(s.code)}">
              <input class="field-input" type="text" data-id-role="${s.id}" value="${escapeHtml(s.role)}" placeholder="Rol" aria-label="Rol de ${escapeHtml(s.code)}">
              <button class="btn btn-sm" type="button" data-save-identity="${s.id}">Guardar</button>
            </div>`
        )
        .join("");

      els.identityUnitsGrid.querySelectorAll("[data-save-identity]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sid = Number(btn.dataset.saveIdentity);
          const name = els.identityUnitsGrid.querySelector(`[data-id-name="${sid}"]`).value.trim();
          const handle = els.identityUnitsGrid.querySelector(`[data-id-handle="${sid}"]`).value.trim();
          const role = els.identityUnitsGrid.querySelector(`[data-id-role="${sid}"]`).value.trim();
          await api(`/api/slots/${sid}`, { method: "PATCH", body: JSON.stringify({ name, handle, role }) });
          showToast(`Identidad de UNIT-0${sid} actualizada`);
        });
      });
    }
  }

  function renderChat() {
    if (!state.data || !els.chatFeed) return;
    const b = state.data.config?.branding || {};
    const userName = b.user_name || "Eter";
    const supName = b.supervisor_name || "Antigravity";
    const msgs = state.data.chat_messages || [];
    const runningSlots = (state.data.slots || []).filter((s) => s.runtime?.status === "running");

    if (!msgs.length && !runningSlots.length && !state.data.antigravity_bridge?.supervisor_typing) {
      els.chatFeed.innerHTML = `
        <div class="chat-empty-state">
          <h3 class="chat-empty-title">Chat Estudio · Sala de Debate</h3>
          <p style="margin:0;font-size:13.5px;line-height:1.6;">
            Escribe <code>@</code> para etiquetar a cualquier unidad (o <code>@todos</code> para debatir en grupo) y pega capturas directo con <code>Ctrl+V</code>.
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
          ? `Tú (${userName})`
          : isSupervisor
            ? `UNIT-00 · ${supName} Supervisor ${m.model ? `(${m.model})` : ""}`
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
        const imgs = Array.isArray(m.images) ? m.images : [];
        const imgsHtml = imgs.length
          ? `<div class="chat-bubble-images">${imgs
              .map((p) => {
                const fname = String(p).split("/").pop();
                const url = `/api/uploads/${encodeURIComponent(fname)}`;
                return `<a href="${url}" target="_blank" rel="noopener noreferrer"><img class="chat-bubble-img" src="${url}" alt="Captura adjunta"></a>`;
              })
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
            ${imgsHtml}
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

    const prevScrollTop = els.chatFeed.scrollTop;
    const wasVisible = state.view === "chat" && els.chatFeed.clientHeight > 0;
    const shouldPin = !wasVisible || state.chatPinnedBottom || isChatNearBottom();

    els.chatFeed.innerHTML = savedHtml + liveHtml + supTypingHtml;

    if (shouldPin) {
      scrollChatToBottom(true);
    } else {
      els.chatFeed.scrollTop = prevScrollTop;
      updateChatJumpButton();
    }

    els.chatFeed.querySelectorAll("img").forEach((img) => {
      if (!img.complete) {
        img.addEventListener("load", () => {
          if (state.chatPinnedBottom && state.view === "chat") scrollChatToBottom(false);
        });
      }
    });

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

  function renderQuotas() {
    if (!state.data || !els.quotasSummaryGrid || !els.ocModelsTbody) return;
    const oc = state.data.opencode_usage || { limits: { monthly_usd: 60, weekly_usd: 30, five_hour_usd: 12 }, totals: {}, models: [] };
    const lim = oc.limits || { monthly_usd: 60, weekly_usd: 30, five_hour_usd: 12 };
    const tot = oc.totals || {};
    const slots = state.data.slots || [];
    const ocSlot = slots.find((s) => s.provider === "opencode");
    const activeOcSlug = ocSlot ? ocSlot.model || ocSlot.recommended?.model || "" : "";

    if (els.ocBudgetSelect && document.activeElement !== els.ocBudgetSelect) {
      const bVal = String(Math.round(Number(state.data.config?.opencode_go_monthly_usd || lim.monthly_usd || 60)));
      if ([...els.ocBudgetSelect.options].some((o) => o.value === bVal)) {
        els.ocBudgetSelect.value = bVal;
      }
    }
    if (els.ocQuotaSubtitle) {
      els.ocQuotaSubtitle.textContent =
        `Ventanas estimadas sobre plan $${lim.monthly_usd}/mes (5h: $${lim.five_hour_usd} · 7d: $${lim.weekly_usd}) · Leído de ~/.local/share/opencode/opencode.db (0 tokens).`;
    }

    const fmtUsd = (v) => `$${Number(v || 0).toFixed(2)}`;
    const fmtTok = (n) => (n >= 1000000 ? `${(n / 1000000).toFixed(2)}M` : n >= 1000 ? `${Math.round(n / 1000)}k` : String(n || 0));
    const meterHtml = (pct, sub = "") => {
      const p = Math.max(0, Math.min(100, Number(pct ?? 100)));
      return `<span class="oc-meter-cell mono-num">
        <strong>${Math.round(p)}%</strong>
        <span class="quota-inline-bar" aria-hidden="true"><span class="quota-inline-fill ${p < 20 ? "is-low" : ""}" style="width:${Math.max(3, p)}%"></span></span>
        ${sub ? `<span class="quiet-meta">${escapeHtml(sub)}</span>` : ""}
      </span>`;
    };

    const codexSlots = slots.filter((s) => s.provider === "codex");
    const ollamaSlot = slots.find((s) => s.provider === "ollama");

    els.quotasSummaryGrid.innerHTML = `
      <div class="quota-summary-card">
        <div class="panel-head-row">
          <h3 class="panel-title">OpenCode Go</h3>
          <span class="quiet-meta mono-num">${(oc.models || []).length} modelos</span>
        </div>
        <div class="quota-summary-row">
          <span>Ventana 5h</span>
          ${meterHtml(tot.free_5h_pct ?? 100, `${fmtUsd(tot.cost_5h)} / ${fmtUsd(lim.five_hour_usd)}`)}
        </div>
        <div class="quota-summary-row">
          <span>Ventana 7d</span>
          ${meterHtml(tot.free_7d_pct ?? 100, `${fmtUsd(tot.cost_7d)} / ${fmtUsd(lim.weekly_usd)}`)}
        </div>
        <div class="quota-summary-row">
          <span>Ventana 30d</span>
          ${meterHtml(tot.free_30d_pct ?? 100, `${fmtUsd(tot.cost_30d)} / ${fmtUsd(lim.monthly_usd)}`)}
        </div>
        <div class="quiet-meta mono-num">Activo en UNIT-07: ${escapeHtml(activeOcSlug || "auto")} · Histórico: ${fmtUsd(tot.cost_all)}</div>
      </div>

      <div class="quota-summary-card">
        <div class="panel-head-row">
          <h3 class="panel-title">Cuentas Codex (5)</h3>
          <span class="quiet-meta mono-num">5h · 7d real</span>
        </div>
        ${codexSlots
          .map((s) => {
            const q = s.quota || {};
            const p5 = q.available ? q.primary_free : 100;
            const p7 = q.available ? Math.round(q.secondary_free ?? 0) : 0;
            return `<div class="quota-summary-row">
              <span>${escapeHtml(s.name)}${s.reserved ? " (Reserva)" : ""}</span>
              ${q.available ? meterHtml(p5, `7d ${p7}%`) : `<span class="quiet-meta">Sin lecturas</span>`}
            </div>`;
          })
          .join("")}
      </div>

      <div class="quota-summary-card">
        <div class="panel-head-row">
          <h3 class="panel-title">Fairy Local (RTX 3050)</h3>
          <span class="quiet-meta mono-num">$0 · Ilimitada</span>
        </div>
        <div class="quota-summary-row">
          <span>Modelo activo</span>
          <strong class="mono-num">${escapeHtml(ollamaSlot ? resolveDisplayModel(ollamaSlot).name : "Ollama")}</strong>
        </div>
        <div class="quota-summary-row">
          <span>Corridas acumuladas</span>
          <span class="mono-num">${ollamaSlot?.totals?.runs || 0} · ${fmtTok((ollamaSlot?.totals?.input_tokens || 0) + (ollamaSlot?.totals?.output_tokens || 0))} tok</span>
        </div>
        <div class="quiet-meta">Biblioteca PDF/MD: ${(state.data.library_docs || []).length} documento(s) indexados · Conocimiento: ${(state.data.knowledge || []).length} temas.</div>
      </div>
    `;

    const qFilter = (state.ocFilter || "").trim().toLowerCase();
    const filteredModels = (oc.models || []).filter(
      (m) => !qFilter || m.slug.toLowerCase().includes(qFilter) || m.display_name.toLowerCase().includes(qFilter)
    );

    els.ocModelsTbody.innerHTML = filteredModels
      .map((m) => {
        const isActive = m.slug === activeOcSlug;
        return `
          <tr class="${isActive ? "oc-row-active" : ""}">
            <td>
              <span class="oc-model-name">${escapeHtml(m.display_name)}</span>
              <span class="oc-model-slug mono-num">${escapeHtml(m.slug)}</span>
            </td>
            <td>${meterHtml(m.free_5h_pct, fmtUsd(m.cost_5h))}</td>
            <td>${meterHtml(m.free_7d_pct, fmtUsd(m.cost_7d))}</td>
            <td>${meterHtml(m.free_30d_pct, fmtUsd(m.cost_30d))}</td>
            <td class="mono-num">
              <div>${fmtUsd(m.cost_all)}</div>
              <div class="quiet-meta">${fmtTok(m.tokens_all)} tok · ${m.steps_all} pasos</div>
            </td>
            <td>
              ${
                isActive
                  ? `<span class="status-pill status-done">Activo</span>`
                  : `<button class="btn btn-sm" type="button" data-pick-oc-model="${escapeHtml(m.slug)}">Usar</button>`
              }
            </td>
          </tr>`;
      })
      .join("");

    els.ocModelsTbody.querySelectorAll("[data-pick-oc-model]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const slug = btn.dataset.pickOcModel;
        await api("/api/slots/7", { method: "PATCH", body: JSON.stringify({ model: slug }) });
        showToast(`UNIT-07 ahora usa ${slug}`);
      });
    });
  }

  function renderAll() {
    if (!state.data) return;
    applyTheme(state.data.config?.theme, state.data.eter_theme, state.data.config?.custom_theme);
    renderBranding();
    renderProjectsAndDocs();
    renderTelemetry();
    renderMiniRoster();
    renderSquad();
    renderQuotas();
    renderFocus();
    renderMissionComposer();
    renderKanban();
    renderChat();
    renderKnowledge();
    renderCompare();
    renderHistory();
  }

  function isChatNearBottom() {
    if (!els.chatFeed || els.chatFeed.clientHeight <= 0) return true;
    return els.chatFeed.scrollHeight - els.chatFeed.scrollTop - els.chatFeed.clientHeight < 90;
  }

  function updateChatJumpButton() {
    if (!els.chatJumpBottomBtn || !els.chatFeed) return;
    const show = state.view === "chat" && els.chatFeed.scrollHeight > els.chatFeed.clientHeight + 120 && !isChatNearBottom();
    els.chatJumpBottomBtn.hidden = !show;
  }

  function scrollChatToBottom(force = false) {
    if (!els.chatFeed) return;
    if (!force && !state.chatPinnedBottom) return;
    state.chatPinnedBottom = true;
    const snap = () => {
      if (!els.chatFeed) return;
      els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
      updateChatJumpButton();
    };
    snap();
    requestAnimationFrame(() => {
      snap();
      requestAnimationFrame(snap);
    });
  }

  function switchSquadSubtab(tab) {
    state.squadSubtab = tab;
    document.querySelectorAll("[data-squad-subtab]").forEach((b) => b.classList.toggle("is-active", b.dataset.squadSubtab === tab));
    ["units", "quotas"].forEach((k) => {
      const panel = document.getElementById(`subtab-squad-${k}`);
      if (panel) panel.classList.toggle("is-visible", k === tab);
    });
    if (tab === "quotas") renderQuotas();
  }

  function switchMissionSubtab(tab) {
    state.missionSubtab = tab;
    document.querySelectorAll("[data-mission-subtab]").forEach((b) => b.classList.toggle("is-active", b.dataset.missionSubtab === tab));
    ["kanban", "broadcast", "compare"].forEach((k) => {
      const panel = document.getElementById(`subtab-mission-${k}`);
      if (panel) panel.classList.toggle("is-visible", k === tab);
    });
    if (tab === "compare") refreshDiffs();
  }

  function switchSettingsSubtab(tab) {
    state.settingsSubtab = tab;
    document.querySelectorAll("[data-settings-subtab]").forEach((b) => b.classList.toggle("is-active", b.dataset.settingsSubtab === tab));
    ["identity", "themes", "bridge", "history"].forEach((k) => {
      const panel = document.getElementById(`subtab-settings-${k}`);
      if (panel) panel.classList.toggle("is-visible", k === tab);
    });
  }

  function switchView(view) {
    let target = view;
    if (view === "quotas") {
      target = "squad";
      switchSquadSubtab("quotas");
    } else if (view === "kanban") {
      target = "missions";
      switchMissionSubtab("kanban");
    } else if (view === "mission") {
      target = "missions";
      switchMissionSubtab("broadcast");
    } else if (view === "compare") {
      target = "missions";
      switchMissionSubtab("compare");
    }
    state.view = target;
    try {
      if (target !== "focus") localStorage.setItem("eterSwarm.view", target);
    } catch {}
    els.pageHeading.textContent = HEADINGS[target] || ".eter Swarm";
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("is-active", b.dataset.view === target));
    document.querySelectorAll(".view-panel").forEach((p) => p.classList.toggle("is-visible", p.id === `view-${target}`));
    if (target === "missions" && state.missionSubtab === "compare") refreshDiffs();
    if (target === "focus") refreshFocusDiff();
    if (target === "chat") {
      scrollChatToBottom(true);
      setTimeout(() => scrollChatToBottom(true), 60);
    }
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
          if (state.view === "missions" && state.missionSubtab === "compare") refreshDiffs();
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
                if (state.chatPinnedBottom) scrollChatToBottom(false);
              }
            }
          }
          const targets = [document.querySelector(`[data-console-slot="${msg.slot_id}"]`)];
          if (state.view === "focus" && state.focusSlotId === msg.slot_id && state.focusTab === "stream") {
            targets.push(document.getElementById("focusStreamBox"));
          }
          targets.filter(Boolean).forEach((box) => {
            box.classList.remove("slot-console-empty");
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
  document.querySelectorAll("[data-squad-subtab]").forEach((b) =>
    b.addEventListener("click", () => switchSquadSubtab(b.dataset.squadSubtab))
  );
  if (els.ocModelSearchInput) {
    els.ocModelSearchInput.addEventListener("input", () => {
      state.ocFilter = els.ocModelSearchInput.value || "";
      renderQuotas();
    });
  }
  if (els.ocBudgetSelect) {
    els.ocBudgetSelect.addEventListener("change", async () => {
      await api("/api/settings", {
        method: "POST",
        body: JSON.stringify({ opencode_go_monthly_usd: Number(els.ocBudgetSelect.value) }),
      });
      showToast("Presupuesto OpenCode Go actualizado");
    });
  }
  document.querySelectorAll("[data-mission-subtab]").forEach((b) =>
    b.addEventListener("click", () => switchMissionSubtab(b.dataset.missionSubtab))
  );
  document.querySelectorAll("[data-settings-subtab]").forEach((b) =>
    b.addEventListener("click", () => switchSettingsSubtab(b.dataset.settingsSubtab))
  );
  if (els.chatFeed) {
    els.chatFeed.addEventListener("scroll", () => {
      state.chatPinnedBottom = isChatNearBottom();
      updateChatJumpButton();
    });
  }
  if (els.chatJumpBottomBtn) {
    els.chatJumpBottomBtn.addEventListener("click", () => {
      scrollChatToBottom(true);
    });
  }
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

  const newProjectDialog = document.getElementById("newProjectDialog");
  const npNameInput = document.getElementById("npNameInput");
  const npCwdInput = document.getElementById("npCwdInput");
  const npShortcuts = document.getElementById("npShortcuts");
  const npBrowserPath = document.getElementById("npBrowserPath");
  const npDirList = document.getElementById("npDirList");
  const npShowHiddenChk = document.getElementById("npShowHiddenChk");
  const npUpBtn = document.getElementById("npUpBtn");
  const npCreateDirChk = document.getElementById("npCreateDirChk");
  let npParentPath = "";

  async function browseProjectDir(path, syncInput = true) {
    try {
      const hidden = npShowHiddenChk && npShowHiddenChk.checked ? "true" : "false";
      const data = await api(`/api/fs/list?path=${encodeURIComponent(path || "")}&show_hidden=${hidden}`);
      npParentPath = data.parent || "";
      if (npBrowserPath) npBrowserPath.textContent = data.current;
      if (syncInput && npCwdInput) npCwdInput.value = data.current;
      if (npUpBtn) npUpBtn.disabled = !npParentPath;
      if (npShortcuts) {
        npShortcuts.innerHTML = (data.shortcuts || [])
          .map(
            (sc) =>
              `<button class="slot-chip" type="button" data-np-shortcut="${escapeHtml(sc.path)}">${escapeHtml(sc.label)}</button>`
          )
          .join("");
        npShortcuts.querySelectorAll("[data-np-shortcut]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const target = btn.dataset.npShortcut;
            if (npCwdInput) npCwdInput.value = target;
            browseProjectDir(target, false);
          });
        });
      }
      if (npDirList) {
        if (!data.dirs || !data.dirs.length) {
          npDirList.innerHTML = `<div class="quiet-meta" style="padding:10px;">Sin subcarpetas visibles aquí. Puedes escribir un nombre nuevo en la ruta arriba para crearla.</div>`;
        } else {
          npDirList.innerHTML = data.dirs
            .map(
              (d) =>
                `<button class="dir-row" type="button" data-np-dir="${escapeHtml(d.path)}">
                  <span>${escapeHtml(d.name)}/</span>
                  <span class="dir-row-hint">Abrir</span>
                </button>`
            )
            .join("");
          npDirList.querySelectorAll("[data-np-dir]").forEach((btn) => {
            btn.addEventListener("click", () => browseProjectDir(btn.dataset.npDir, true));
          });
        }
      }
    } catch (err) {
      showToast(err.message);
    }
  }

  document.getElementById("newProjectBtn").addEventListener("click", async () => {
    if (!newProjectDialog) return;
    npNameInput.value = "";
    npCreateDirChk.checked = true;
    newProjectDialog.showModal();
    await browseProjectDir("", true);
    npNameInput.focus();
  });

  if (npUpBtn) {
    npUpBtn.addEventListener("click", () => {
      if (npParentPath) browseProjectDir(npParentPath, true);
    });
  }
  if (npShowHiddenChk) {
    npShowHiddenChk.addEventListener("change", () => {
      browseProjectDir(npBrowserPath?.textContent || "", false);
    });
  }
  const closeNpDialog = () => newProjectDialog && newProjectDialog.close();
  document.getElementById("closeProjectDialogBtn")?.addEventListener("click", closeNpDialog);
  document.getElementById("cancelProjectDialogBtn")?.addEventListener("click", closeNpDialog);

  document.getElementById("newProjectForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = npNameInput.value.trim();
    const cwd = npCwdInput.value.trim();
    if (!name || !cwd) return;
    try {
      const p = await api("/api/projects", {
        method: "POST",
        body: JSON.stringify({
          name,
          cwd,
          create_dir: Boolean(npCreateDirChk && npCreateDirChk.checked),
        }),
      });
      els.defaultCwdInput.value = p.cwd;
      if (els.projectCwdPreview) els.projectCwdPreview.textContent = p.cwd;
      els.missionCwd.value = p.cwd;
      els.pipeCwd.value = p.cwd;
      closeNpDialog();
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
    const b = state.data?.config?.branding || {};
    const supName = b.supervisor_name || "Antigravity";
    const supHandle = b.supervisor_handle || "antigravity";
    const bridge = state.data?.antigravity_bridge || {};
    const agStatus = bridge.listener_active
      ? "En escucha · 0% CPU"
      : bridge.gemini_api_configured
        ? "Gemini Live"
        : "Buzón MCP";
    const list = [{ tag: `@${supHandle}`, name: `UNIT-00 · ${supName}`, desc: `Supervisor (${agStatus})` }];
    (state.data?.slots || []).forEach((s) => {
      const q = s.quota || {};
      const qTxt = q.unlimited
        ? "∞ $0"
        : q.available
          ? `5h ${Math.round(q.primary_free ?? 0)}% libre`
          : "";
      const roleTxt = s.reserved ? "Descanso laboral" : s.role;
      list.push({
        tag: `@${s.handle || `unit${s.id}`}`,
        name: `${s.code} · ${s.name}`,
        desc: qTxt ? `${roleTxt} · ${qTxt}` : roleTxt,
      });
    });
    list.push({ tag: "@todos", name: "Consejo de Debate", desc: "Todas las unidades activas + Supervisor" });
    return list;
  }

  function renderChatImgStrip() {
    if (!els.chatImgStrip) return;
    if (!state.chatImages.length) {
      els.chatImgStrip.hidden = true;
      els.chatImgStrip.innerHTML = "";
      return;
    }
    els.chatImgStrip.hidden = false;
    els.chatImgStrip.innerHTML = state.chatImages
      .map(
        (img, idx) => `
          <div class="chat-img-chip">
            <img class="chat-img-thumb" src="${escapeHtml(img.url)}" alt="${escapeHtml(img.name || "Captura")}">
            <span style="font-size:11px;max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(img.name || "imagen")}</span>
            <button class="btn btn-sm btn-ghost" type="button" data-rm-chat-img="${idx}" aria-label="Quitar imagen" style="padding:1px 6px;font-size:11px;">×</button>
          </div>`
      )
      .join("");
    els.chatImgStrip.querySelectorAll("[data-rm-chat-img]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.chatImages.splice(Number(btn.dataset.rmChatImg), 1);
        renderChatImgStrip();
      });
    });
  }

  async function uploadChatImageFile(file) {
    if (!file || !file.type.startsWith("image/")) return;
    const dataUrl = await new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(fr.result);
      fr.onerror = reject;
      fr.readAsDataURL(file);
    });
    const res = await api("/api/uploads", {
      method: "POST",
      body: JSON.stringify({ filename: file.name || "captura.png", data_url: dataUrl }),
    });
    state.chatImages.push({ path: res.path, url: res.url, name: res.name });
    renderChatImgStrip();
    showToast(`Imagen adjunta: ${res.name}`);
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
    if (!message && !state.chatImages.length) return;
    const slots = els.chatTargetSelect.value
      .split(",")
      .map((n) => Number(n.trim()))
      .filter((n) => !Number.isNaN(n));
    const web_mode = els.chatWebMode ? els.chatWebMode.value : "auto";
    const cognitive_mode = els.chatCognitiveMode ? els.chatCognitiveMode.value : "auto";
    const auto_learn = els.chatAutoLearnChk ? Boolean(els.chatAutoLearnChk.checked) : true;
    const images = state.chatImages.map((i) => i.path);
    els.chatInput.value = "";
    state.chatImages = [];
    state.chatPinnedBottom = true;
    renderChatImgStrip();
    autoResizeChatInput();
    try {
      const res = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify({
          message: message || "(Imagen adjunta)",
          slots,
          images,
          resume: Boolean(els.chatResumeChk && els.chatResumeChk.checked),
          web_mode,
          cognitive_mode,
          auto_learn,
        }),
      });
      if (res.note_only) {
        showToast("Publicado en la sala · Etiqueta con @ para despertar a un agente");
      } else {
        const count = (res.launched || []).length;
        showToast(count > 1 ? `Debate lanzado a ${count} agentes en paralelo` : "Mensaje enviado");
      }
    } catch (err) {
      showToast(err.message);
    }
  }
  document.getElementById("chatSendBtn").addEventListener("click", sendStudioChat);
  if (els.chatAttachBtn && els.chatFileInput) {
    els.chatAttachBtn.addEventListener("click", () => els.chatFileInput.click());
    els.chatFileInput.addEventListener("change", async () => {
      for (const f of Array.from(els.chatFileInput.files || [])) {
        try {
          await uploadChatImageFile(f);
        } catch (err) {
          showToast(err.message);
        }
      }
      els.chatFileInput.value = "";
    });
  }
  els.chatInput.addEventListener("paste", async (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const imgItems = items.filter((it) => it.type && it.type.startsWith("image/"));
    if (!imgItems.length) return;
    e.preventDefault();
    for (const it of imgItems) {
      const file = it.getAsFile();
      if (file) {
        try {
          await uploadChatImageFile(file);
        } catch (err) {
          showToast(err.message);
        }
      }
    }
  });
  if (els.chatComposerBox) {
    els.chatComposerBox.addEventListener("dragover", (e) => e.preventDefault());
    els.chatComposerBox.addEventListener("drop", async (e) => {
      const files = Array.from(e.dataTransfer?.files || []).filter((f) => f.type.startsWith("image/"));
      if (!files.length) return;
      e.preventDefault();
      for (const f of files) {
        try {
          await uploadChatImageFile(f);
        } catch (err) {
          showToast(err.message);
        }
      }
    });
  }
  if (els.saveBrandingBtn) {
    els.saveBrandingBtn.addEventListener("click", async () => {
      await api("/api/branding", {
        method: "POST",
        body: JSON.stringify({
          app_name: els.brandAppName?.value.trim(),
          app_subtitle: els.brandAppSub?.value.trim(),
          user_name: els.brandUserName?.value.trim(),
          supervisor_name: els.brandSupName?.value.trim(),
          supervisor_handle: els.brandSupHandle?.value.trim(),
        }),
      });
      showToast("Identidad y nombres guardados");
    });
  }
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
  async function uploadLibraryFiles(files) {
    for (const f of Array.from(files || [])) {
      try {
        if (els.libraryUploadBtn) {
          els.libraryUploadBtn.disabled = true;
          els.libraryUploadBtn.textContent = "Indexando...";
        }
        const dataUrl = await new Promise((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve(r.result);
          r.onerror = () => reject(new Error("No se pudo leer el archivo"));
          r.readAsDataURL(f);
        });
        const res = await api("/api/library/upload", {
          method: "POST",
          body: JSON.stringify({ filename: f.name, data_url: dataUrl }),
        });
        showToast(`Indexado: ${res.doc.name} (${res.doc.pages} pág · ${res.doc.chunks} bloques)`);
      } catch (err) {
        showToast(err.message);
      } finally {
        if (els.libraryUploadBtn) {
          els.libraryUploadBtn.disabled = false;
          els.libraryUploadBtn.textContent = "+ Subir PDF";
        }
      }
    }
  }
  if (els.libraryUploadBtn && els.libraryFileInput) {
    els.libraryUploadBtn.addEventListener("click", () => els.libraryFileInput.click());
    els.libraryFileInput.addEventListener("change", async () => {
      await uploadLibraryFiles(els.libraryFileInput.files);
      els.libraryFileInput.value = "";
    });
  }
  if (els.fairyLibraryBox) {
    els.fairyLibraryBox.addEventListener("dragover", (e) => e.preventDefault());
    els.fairyLibraryBox.addEventListener("drop", async (e) => {
      if (!e.dataTransfer?.files?.length) return;
      e.preventDefault();
      await uploadLibraryFiles(e.dataTransfer.files);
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

  // Restore view from ?view= query param or last active localStorage view
  (() => {
    const qp = new URLSearchParams(location.search).get("view");
    const saved = (() => {
      try {
        return localStorage.getItem("eterSwarm.view");
      } catch {
        return null;
      }
    })();
    const valid = new Set(["chat", "squad", "quotas", "missions", "docs", "supervisor"]);
    const initial = valid.has(qp) ? qp : valid.has(saved) ? saved : "chat";
    switchView(initial);
  })();

  connectWs();
})();
