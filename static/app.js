(() => {
  const state = {
    data: null,
    ws: null,
    view: "chat",
    squadSubtab: "units",
    ocFilter: "",
    missionSubtab: "kanban",
    settingsSubtab: "menu",
    chatPinnedBottom: true,
    chatPositions: new Map(),
    restoreChatPosition: true,
    focusSlotId: 1,
    focusRightTab: "diff", // diff | preview
    previewMobile: false,
    activeDoc: "CONTEXTO_ETER.md",
    chatAttachments: [],
    pendingChatSends: new Map(),
    chatDrafts: new Map(),
    chatSending: false,
    diffs: {},
  };

  function unavailable(s) {
    if (s.personal) return !s.enabled ? "En pausa" : !s.runtime?.auth?.checked ? "Sin verificar" : s.runtime.auth.logged_in ? "" : "Revisar conexión";
    if (s.provider === "claude" && !s.runtime?.auth?.checked) return "Sesión sin verificar";
    if (!s.runtime?.auth?.logged_in) return s.reserved ? "Reserva · sin sesión" : "Sin sesión";
    if (s.reserved) return "Reserva";
    if (s.runtime.cooldown_remaining_s > 0) return "En pausa";
    if (!s.quota?.available) return "Cuota sin verificar";
    if ([s.quota.primary_free, s.quota.secondary_free, s.quota.monthly_free].some(n => Number.isFinite(n) && n <= 30)) return "Cuota baja";
    return "";
  }

  function unitStatusDotClass(s) {
    const st = unitStatus(s);
    if (st === "running") return "is-running";
    if (st === "error" || st === "stopped") return "is-error";
    if (unavailable(s)) return "is-warn";
    return "is-ok";
  }

  const EFFORT_LABELS = {
    minimal: "Mínimo",
    none: "Sin esfuerzo",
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
    pipelinesStrip: document.getElementById("pipelinesStrip"),
    kanbanBoard: document.getElementById("kanbanBoard"),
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
    chatLeaderName: document.getElementById("chatLeaderName"),
    studioProjects: document.getElementById("studioProjectsList"),
    chatProjectBadge: document.getElementById("chatProjectBadge"),
    chatJumpBottomBtn: document.getElementById("chatJumpBottomBtn"),
    chatInput: document.getElementById("chatInput"),
    chatComposerBox: document.getElementById("chatComposerBox"),
    chatImgStrip: document.getElementById("chatImgStrip"),
    chatFileInput: document.getElementById("chatFileInput"),
    chatAttachBtn: document.getElementById("chatAttachBtn"),
    chatAdminChk: document.getElementById("chatAdminChk"),
    chatNetworkChk: document.getElementById("chatNetworkChk"),
    chatAllowWriteChk: document.getElementById("chatAllowWriteChk"),
    chatAllowWriteLabel: document.getElementById("chatAllowWriteLabel"),
    approvePlan: document.getElementById("approvePlanBtn"),
    cancelPlan: document.getElementById("cancelPlanBtn"),
    chatSend: document.getElementById("chatSendBtn"),
    chatStage: document.getElementById("chatStage"),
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
    focus: "Foco de unidad",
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
    if (!res.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map(item => item.msg).join(" · ") : data.detail;
      throw Object.assign(new Error(detail || `HTTP ${res.status}`), { status: res.status });
    }
    return data;
  }

  function applyTheme(themeName, eterTheme, customTheme) {
    const root = document.documentElement;
    root.setAttribute("data-theme", themeName || "sekai-eter");
    // Sekai uses the local font. Keep the optional display face for other themes.
    if (themeName && themeName !== "sekai-eter" && !document.getElementById("alternateFonts")) {
      const fonts = document.createElement("link");
      fonts.id = "alternateFonts";
      fonts.rel = "stylesheet";
      fonts.href = "https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap";
      document.querySelector('link[href="/static/sections.css"]').before(fonts);
    }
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
    if (slot.personal) return {name:slot.model || accounts.label(slot.connector),effort:"",slug:slot.model,isAuto:!slot.model};
    // Claude's model and effort are chosen per conversation in the agent selector;
    // without a choice the CLI uses its own default.
    if (slot.provider === "claude") return { slug: "", name: "Predeterminado de Claude Code", effort: "Según selector", isAuto: true };
    const rt = slot.runtime || {};
    const slug = (rt.status === "running" ? rt.active_model : "") || slot.model || rt.active_model || slot.recommended?.model || "auto";
    const found = (slot.available_models || []).find((m) => m.slug === slug);
    const name = found ? found.display_name : slug;
    const eff = (rt.status === "running" ? rt.active_effort : "") || (slot.model ? slot.effort : slot.recommended?.effort) || slot.effort || "medium";
    return { slug, name, effort: eff, isAuto: !slot.model };
  }

  const phases = {
    IDLE: "En espera",
    PLANNING: "Preparando el plan",
    DEBATING: "Revisión interna",
    WAITING_APPROVAL: "Pendiente de aprobación",
    EXECUTING: "En ejecución",
    COMPLETED: "Finalizado",
  };

  function eventFor(slot) {
    return state.data.orchestration?.events?.find(event => event.agent_id === slot.id);
  }

  function unitStatus(slot) {
    // A previous mission failure is part of its history, not a failed login.
    const flow = state.data.orchestration;
    if (!flow?.busy && ["IDLE", "COMPLETED"].includes(flow?.state)) return "idle";
    const st = eventFor(slot)?.state;
    return st === "thinking" || st === "working" ? "running" : st || "idle";
  }

  function unitRole(slot) {
    const flow = state.data.orchestration;
    if (slot.id === flow?.leader_id) return slot.id === 1 ? "Líder" : "Líder de respaldo";
    if (slot.id === flow?.critic_id && eventFor(slot)?.role !== "Worker") return "IA Crítico";
    return eventFor(slot)?.role || "Sin asignación";
  }

  function progressText(slot) {
    const event = eventFor(slot);
    if (!event) return unavailable(slot) || (slot.provider === "opencode" ? "Disponible para editar archivos · sin terminal" : "En espera");
    const label = {idle:"En espera", thinking:"Analizando", working:"En curso", done:"Listo", error:"Error"};
    const time = event.timestamp && new Date(event.timestamp).toLocaleTimeString();
    const task = Object.hasOwn(phases, event.current_task) ? phases[event.current_task] : event.current_task;
    const flow = state.data.orchestration;
    const history = !flow?.busy && ["IDLE", "COMPLETED"].includes(flow?.state);
    return [history ? "Última actividad" : "", time, label[event.state], task, event.log_snippet].filter(Boolean).join(" · ");
  }

  function renderTelemetry() {
    if (!state.data) return;
    const slots = squadUnits();
    const logged = slots.filter((s) => s.runtime?.auth?.logged_in).length;
    const running = slots.filter((s) => unitStatus(s) === "running").length;
    els.statAuth.textContent = `${logged}/${slots.length}`;
    els.statRunning.textContent = String(running);
  }

  function renderMiniRoster() {
    if (!state.data) return;
    const active = document.activeElement?.dataset?.minion;
    const html = squadUnits().map(s => {
      const selected = state.general && state.data.general_chat?.agent_id === s.id;
      const name = escapeHtml(s.name);
      const info = unitStatus(s) === "running" ? "Activo" : unavailable(s);
      return `<div class="minion-entry">
        <button type="button" data-minion="${s.id}" aria-label="Chats y rutinas de ${name}" aria-pressed="${!!selected}">
          ${workbench.badge(s)}<span>${name}${info ? `<small>${escapeHtml(info)}</small>` : ""}</span>
        </button>
        <button type="button" data-jump-slot="${s.id}" aria-label="Ficha de ${name}" title="Ficha de ${name}">${compactIcon("more")}</button>
      </div>`;
    }).join("");
    if (els.miniRoster.dataset.rendered === html) return;
    els.miniRoster.dataset.rendered = html;
    els.miniRoster.innerHTML = html;
    if (active) els.miniRoster.querySelector(`[data-minion="${active}"]`)?.focus({preventScroll:true});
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

  function syncProjectDefaults() {
    const defCwd = state.data.config?.default_cwd || "";
    if (!els.defaultCwdInput.value) els.defaultCwdInput.value = defCwd;
    if (els.projectCwdPreview) els.projectCwdPreview.textContent = defCwd || "~";
    if (els.qualityGatesInput && !els.qualityGatesInput.dataset.loaded) {
      els.qualityGatesInput.value = (state.data.config?.quality_gates || []).join(" ; ");
      els.qualityGatesInput.dataset.loaded = "1";
    }
  }

  const accounts = window.createAgentAccounts?.({api,units:squadUnits,showToast});
  let lastSquadHtml = "";
  // Squad = configurable slots + units outside config (Claude Code).
  function squadUnits() {
    return [...(state.data?.slots || []), ...(state.data?.external_units || [])];
  }

  function accessValue(value, perMission) {
    if (value == null) return "Sin dato";
    if (!value) return "No";
    return perMission ? "Sí · si la misión lo aprueba" : "Sí";
  }

  function accessHtml(s) {
    const a = s.access || {};
    const rows = [
      ["write", "Escritura", accessValue(a.write, a.per_mission)],
      ["network", "Red", accessValue(a.network, a.per_mission)],
      ["terminal", "Terminal", accessValue(a.terminal, false)],
    ];
    return `<dl class="unit-access" aria-label="Permisos de ${escapeHtml(s.name)}">${rows
      .map(([key, label, value]) => `<div data-access="${key}"><dt>${label}</dt><dd>${escapeHtml(value)}</dd></div>`)
      .join("")}</dl>`;
  }

  let claudeRequest = null, nextClaudeCheck = 0;
  function checkClaudeSession() {
    const current = state.data?.external_units?.find(u => u.provider === "claude");
    if (!current || document.hidden) return;
    if (claudeRequest || Date.now() < nextClaudeCheck) return claudeRequest;
    const checked = current.quota?.checked_at * 1000;
    if (current.quota?.available && checked && Date.now() - checked < 120000 && checked <= Date.now()) return;
    nextClaudeCheck = Date.now() + 60000;
    claudeRequest = api("/api/chat/claude/status").then(st => {
      const unit = state.data?.external_units?.find(u => u.provider === "claude");
      if (!unit) return;
      unit.runtime.auth = { ...unit.runtime.auth, logged_in: !!st.connected, checked: true, installed: st.installed };
      unit.quota = st.connected && st.quota ? st.quota : {available:false};
      renderTelemetry();
      renderMiniRoster();
      if (state.view === "squad" || state.view === "focus") renderActivePanel();
      if (document.getElementById("quotaSheet")?.open) workbench.refreshQuotas();
    }).catch(() => {}).finally(() => { claudeRequest = null; });
    return claudeRequest;
  }

  function claudeQuotaDetails(q) {
    if (!q?.available) return '<p class="quiet-meta">Cuota sin verificar</p>';
    return [["5 horas", "primary"], ["7 días", "secondary"]].map(([label, key]) => {
      const free = q[key + "_free"], reset = q[key + "_resets_at"];
      if (!Number.isFinite(free)) return "";
      const date = reset ? new Date(reset * 1000).toLocaleString("es-MX", {day:"numeric", month:"short", hour:"2-digit", minute:"2-digit"}) : "";
      return `<div class="quota-summary-row"><span>${label} · <strong>${Math.round(free)}% libre</strong></span>
        <span class="quiet-meta">${date ? "Reinicio " + escapeHtml(date) : ""}</span></div>`;
    }).join("");
  }

  const compactIcon = name => `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><use href="#wi-${name}"/></svg>`;

  function inlineQuota(q) {
    const meter = (key, label) => {
      const value = q.available ? q[key + "_free"] : null;
      const valid = Number.isFinite(value);
      const pct = valid ? Math.min(100, Math.max(0, Math.round(value))) : 0;
      const text = q.unlimited ? "∞" : valid ? pct + "%" : "—";
      return `<span class="unit-meter${valid && value <= 30 ? " low" : ""}" title="${label} · ${valid ? text + " libre" : q.unlimited ? "Sin límite" : "Sin dato"}">
        <span class="meter-track" aria-hidden="true"><i class="quota-inline-fill" style="width:${pct}%"></i></span>
        <span><span class="compact-sr">${label} </span>${text}</span>
      </span>`;
    };
    return `<span class="quota-inline">${meter("primary","5h")}${meter("secondary","7d")}</span>`;
  }

  function priorityIssue(s) {
    if (s.reserved || unitStatus(s) === "running") return null;
    const status = unavailable(s);
    if (unitStatus(s) === "error") return {rank:0, text:"Error en la tarea"};
    if (!status) return null;
    if (status !== "Cuota baja") return {rank:status === "Sin sesión" ? 1 : 3, text:status};
    const limits = [["primary","5 h"],["secondary","7 días"],["monthly","30 días"]]
      .filter(([k]) => Number.isFinite(s.quota[k + "_free"]))
      .sort(([a],[b]) => s.quota[a + "_free"] - s.quota[b + "_free"]);
    const [key, label] = limits[0];
    const value = Math.max(0, Math.round(s.quota[key + "_free"]));
    const date = new Date(s.quota[key + "_resets_at"] * 1000);
    const reset = date > Date.now() ? " · Reinicio " + date.toLocaleString("es-MX",
      {day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"}) : "";
    return {rank:2, value, text:"Cuota libre de " + label + reset};
  }

  const unitAlert = document.getElementById("unitAlert");
  unitAlert.onclick = () => openFocusSlot(Number(unitAlert.dataset.unit));
  function prioritizedUnits() {
    const rows = squadUnits().map(unit => ({unit, issue:priorityIssue(unit)}));
    rows.sort((a,b) => (a.issue?.rank ?? 4) - (b.issue?.rank ?? 4) ||
      (a.issue?.value ?? 0) - (b.issue?.value ?? 0));
    const {unit,issue} = rows[0] || {};
    const count = rows.filter(row => row.issue).length;
    document.getElementById("unitCount").textContent = "Unidades · " + rows.length;
    unitAlert.hidden = !issue;
    if (issue) {
      unitAlert.dataset.unit = unit.id;
      const mark = issue.value == null ? compactIcon("shield") : issue.value + "%";
      const html = `<span class="priority-ring" style="--part:${issue.value ?? 100}%">${mark}</span>
        <span class="priority-copy"><small>${count > 1 ? count + " avisos" : "Requiere atención"}</small>
        <strong>${escapeHtml(unit.name)}</strong><span>${escapeHtml(issue.text)}</span></span>
        <span class="priority-cta">Revisar ficha ›</span>`;
      if (unitAlert.innerHTML !== html) unitAlert.innerHTML = html;
    }
    return rows.map(row => row.unit);
  }

  function renderSquad() {
    if (!state.data) return;
    checkClaudeSession();
    const html = prioritizedUnits()
      .map((s) => {
        const external = s.provider === "claude";
        const rt = s.runtime || {};
        const st = unitStatus(s);
        const logged = Boolean(rt.auth?.logged_in);
        const isRunning = st === "running";
        const dm = resolveDisplayModel(s);
        const totals = s.totals || { runs: 0, input_tokens: 0, output_tokens: 0 };
        const totText = totals.runs
          ? `${totals.runs} corridas · ${(totals.input_tokens + totals.output_tokens).toLocaleString()} tok`
          : `Sin corridas`;
        const q = s.quota || {};
        const dotCls = unitStatusDotClass(s);
        const statusText = isRunning ? "Activo" : unavailable(s) || statusLabel(st);
        const quotaInlineHtml = inlineQuota(q);

        return `
          <article class="slot-card" data-slot="${s.id}">
            <button type="button" class="unit-row" data-focus-slot="${s.id}">
              <span class="unit-name-wrap">
                ${workbench.badge(s)}
                <span class="unit-identity">
                  <strong class="slot-name">${escapeHtml(s.name)}</strong>
                  <span class="slot-role">${escapeHtml(s.role)}</span>
                </span>
              </span>
              <span class="agent-state ${dotCls}"><span class="slot-status-dot ${dotCls}" aria-hidden="true"></span>${escapeHtml(statusText)}</span>
              ${quotaInlineHtml}
            </button>
            <details class="slot-more-details">
              <summary class="slot-more-summary" aria-label="Ajustar ${escapeHtml(s.name)}" title="Ajustar ${escapeHtml(s.name)}">${compactIcon("more")}</summary>
              <div class="slot-more-body">
                <span class="quiet-meta">${escapeHtml(unitRole(s))} · ${escapeHtml(dm.name)} · ${escapeHtml(effortLabel(dm.effort))} · ${totText}${rt.worktree_branch ? " · "+escapeHtml(rt.worktree_branch) : ""}</span>
                ${!logged && external ? `<button class="btn btn-sm" type="button" data-login-claude>Login</button>` : ""}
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

            <div class="slot-prompt-bar" data-console-slot="${s.id}" role="status">
              <div class="log-line kind-system">${escapeHtml(progressText(s))}</div>
            </div>

                <button type="button" class="btn btn-sm" data-minion="${s.id}">Chats y rutinas</button>
                <span class="quiet-meta">@${escapeHtml(s.handle || `unit${s.id}`)}</span>
                ${s.personal ? `<div class="account-info"><span>${escapeHtml(accounts.label(s.connector))} · Misiones y chat</span><button type="button" class="btn btn-sm" data-agent-account="${s.id}">Cuenta</button></div>` : external ? `<div class="slot-config-grid">
                  <div class="field"><span class="field-label">Modelo</span><span class="mono-num">Se elige en el selector de agentes</span></div>
                  <div class="field"><span class="field-label">Proveedor</span><span class="mono-num">${escapeHtml(s.provider)}</span></div>
                  <div class="field"><span class="field-label">Sandbox</span><span class="mono-num">Por misión: write o read-only</span></div>
                </div>
                <div class="slot-config-actions">
                  <span class="quiet-meta mono-num">${escapeHtml(s.code)} · ${escapeHtml(statusText)}</span>
                </div>` : `<div class="slot-config-grid">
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
                </div>`}
              </div>
            </details>
          </article>`;
      })
      .join("");

    if (html === lastSquadHtml) return;
    lastSquadHtml = html;
    const active = document.activeElement;
    const focusedUnit = active.closest?.("#squadGrid [data-slot]")?.dataset.slot;
    const changed = [...els.squadGrid.querySelectorAll("details[open] select[data-field]")].filter(select =>
      select.value !== (select.querySelector("option[selected]") || select.options[0])?.value);
    const opened = [...els.squadGrid.querySelectorAll("details[open]")].map(el => el.closest("[data-slot]").dataset.slot);
    els.squadGrid.innerHTML = html;
    for (const id of opened) {
      const details = els.squadGrid.querySelector(`[data-slot="${id}"] details`);
      if (details) details.open = true;
    }

    for (const select of changed) {
      const {field, slotId} = select.dataset;
      const target = els.squadGrid.querySelector(`select[data-field="${field}"][data-slot-id="${slotId}"]`);
      if (target && [...target.options].some(option => option.value === select.value)) target.value = select.value;
    }
    if (focusedUnit) {
      const row = els.squadGrid.querySelector(`[data-slot="${focusedUnit}"]`);
      const target = [...(row?.querySelectorAll("button, summary, select") || [])]
        .find(el => el.tagName === active.tagName && el.className === active.className && el.dataset.field === active.dataset.field);
      target?.focus({preventScroll:true});
    }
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

    els.squadGrid.querySelectorAll("[data-login-claude]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api("/api/chat/claude/login", { method: "POST" });
          showToast("La autorización de Claude se abre en el navegador de la PC.");
        } catch (err) {
          showToast(err.message);
        }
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

    els.squadGrid.querySelectorAll("[data-console-slot]").forEach((box) => {
      box.scrollTop = box.scrollHeight;
    });
  }

  const planTitle = document.getElementById("planTitle");
  const planObjectiveToggle = document.getElementById("planObjectiveToggle");
  let planObjective;
  let planObjectivePreview;

  function showPlanObjective(expanded) {
    planTitle.textContent = expanded ? planObjective : planObjectivePreview;
    planObjectiveToggle.setAttribute("aria-expanded", String(expanded));
    planObjectiveToggle.textContent = expanded ? "Contraer objetivo" : "Ver objetivo completo";
  }

  planObjectiveToggle.addEventListener("click", () => {
    showPlanObjective(planObjectiveToggle.getAttribute("aria-expanded") !== "true");
  });

  function renderKanban() {
    if (!state.data) return;
    const flow = state.data.orchestration;
    const plan = flow?.plan;
    const objective = plan?.objective || "Plan del líder";
    if (objective !== planObjective) {
      planObjective = objective;
      const characters = Array.from(objective);
      const isLong = characters.length > 120;
      planObjectivePreview = isLong ? characters.slice(0, 120).join("").trimEnd() + "…" : objective;
      planObjectiveToggle.hidden = !isLong;
      showPlanObjective(false);
    }
    document.getElementById("planSummary").textContent = [
      phases[flow?.state], plan && "Versión " + flow.revision,
      plan && (flow.allow_write ? "Con escritura" : "Solo lectura"), flow?.error,
      !plan && !flow?.busy && "Describe una idea en el chat para empezar.",
    ].filter(Boolean).join(" · ");

    const tasks = plan?.tasks || [];
    const done = tasks.filter(t => t.status === "done").length;
    const blocked = tasks.filter(t => ["blocked","error"].includes(t.status)).length;
    const pct = tasks.length ? Math.round(done * 100 / tasks.length) : 0;
    const headline = flow?.admin_pending ? "Autorización pendiente" :
      flow?.state === "WAITING_APPROVAL" ? "Revisa el plan" :
      blocked ? (blocked === 1 ? "1 tarea bloqueada" : blocked + " tareas bloqueadas") :
      phases[flow?.state] || "Estado de la misión";
    const priority = document.getElementById("missionPriority");
    priority.hidden = !tasks.length;
    if (tasks.length) {
      const content = `<span class="priority-ring" style="--part:${pct}%">${pct}%</span>
        <span class="priority-copy"><small>Progreso de la misión</small><strong>${escapeHtml(headline)}</strong>
        <span>${tasks.length === 1 ? (done ? "1 tarea completada" : "1 tarea pendiente") : done + " de " + tasks.length + " tareas completadas"}</span></span>`;
      if (priority.innerHTML !== content) priority.innerHTML = content;
    }
    workbench.board(plan);

    // Earlier work remains available without the old execution controls.
    const legacy = [...(state.data.pipelines || []), ...(state.data.kanban || [])];
    els.pipelinesStrip.innerHTML = legacy.length ? `<details class="panel-box">
      <summary>Misiones anteriores · ${legacy.length}</summary>
      ${legacy.map(row => `<div class="history-row"><strong>${escapeHtml(row.title)}</strong>
        <span class="quiet-meta">${escapeHtml(row.status || row.column_name)}</span></div>`).join("")}
    </details>` : "";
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

  async function cleanWorktree(slotId, refresh) {
    if (!window.confirm("¿Eliminar el worktree de esta unidad? Se perderán los cambios sin guardar en Git.")) return;
    try {
      const result = await api(`/api/slots/${slotId}/worktree/cleanup`, { method: "POST" });
      showToast(result.message);
      await refresh();
    } catch (err) {
      showToast(err.message);
    }
  }

  async function refreshDiffs() {
    if (!state.data) return;
    const diffs = state.diffs;
    await Promise.all(
      state.data.slots.map(async (s) => {
        try {
          diffs[s.id] = await api(`/api/slots/${s.id}/diff`);
        } catch {
          diffs[s.id] = { diff: "", files: 0, worktree: false };
        }
      })
    );
    if (state.diffs === diffs) renderCompare();
  }

  function renderCompare() {
    if (!state.data) return;
    els.compareGrid.innerHTML = state.data.slots
      .map((s) => {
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
              <span class="status-pill status-${unitStatus(s)}">${escapeHtml(statusLabel(unitStatus(s)))}</span>
            </div>
            <div class="compare-output">${escapeHtml(progressText(s))}</div>
            <div class="compare-diff-actions">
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
      btn.addEventListener("click", () => cleanWorktree(btn.dataset.cleanWt, refreshDiffs));
    });
  }

  function renderHistory() {
    if (!state.data) return;
    const archive = document.getElementById("chatArchive");
    const archived = (state.data.chat_messages || []).filter(m =>
      m.project_id === state.data.active_project.id && !isLeaderChat(m));
    archive.innerHTML = archived.map(m => {
      const sender = m.role === "user" ? "Tú" :
        state.data.slots.find(slot => slot.id === m.slot_id)?.name || "Supervisor";
      return `<details>
        <summary>${escapeHtml(sender)} · ${new Date(m.created_at * 1000).toLocaleString()}</summary>
        <div class="log-line">${escapeHtml(m.content)}</div>
        ${m.content_truncated ? `<button class="btn btn-sm" type="button" data-archive="${escapeHtml(m.id)}">Mostrar texto completo</button>` : ""}
      </details>`;
    }).join("") || '<p class="quiet-meta">Sin mensajes anteriores en el historial reciente.</p>';
    archive.querySelectorAll("[data-archive]").forEach(button => {
      button.addEventListener("click", async () => {
        try {
          const text = await fullAnswer(archived.find(m => m.id === button.dataset.archive));
          button.previousElementSibling.textContent = text;
          button.remove();
        } catch (error) { showToast(error.message); }
      });
    });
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
            <div class="history-run-meta mono-num">
              ${((r.input_tokens || 0) + (r.output_tokens || 0)).toLocaleString()} tok<br>
              ${new Date((r.started_at || 0) * 1000).toLocaleString()}
            </div>
          </div>`
      )
      .join("");
  }

  async function openFocusSlot(slotId) {
    state.focusSlotId = slotId;
    if (state.view !== "focus") switchSquadSubtab("units");
    switchView("focus");
  }

  async function refreshFocusDiff() {
    if (!state.data) return;
    const id = state.focusSlotId;
    // Claude has no slot worktree; /api/slots/8/* does not exist.
    if (!state.data.slots.some((s) => s.id === id)) return;
    const projectId = state.data.active_project.id;
    let diff;
    try {
      diff = await api(`/api/slots/${id}/diff`);
    } catch {
      diff = { diff: "", status: "", files: 0, worktree: false };
    }
    if (state.data.active_project.id !== projectId || state.focusSlotId !== id) return;
    state.diffs[id] = diff;
    if (state.view === "focus") renderFocus();
  }

  function renderFocus() {
    if (!state.data || !els.focusSlotTabs || !els.focusSplitContainer) return;
    const focused = document.activeElement;
    const activeSlot = focused.dataset.switchFocus;
    const activeMode = focused.dataset.frtab;
    const activeControl = els.focusSplitContainer.contains(focused) && focused.id;
    const textField = activeControl && focused instanceof HTMLInputElement;
    const draft = textField && [focused.value, focused.selectionStart, focused.selectionEnd];

    els.focusSlotTabs.innerHTML = squadUnits()
      .map((s) => {
        const active = s.id === state.focusSlotId;
        const dm = resolveDisplayModel(s);
        return `
          <button class="slot-chip ${active ? "is-selected" : ""}" type="button" aria-pressed="${active}" data-switch-focus="${s.id}"
            title="${escapeHtml(s.name)} (${escapeHtml(dm.name)})">
            <span class="slot-status-dot ${unitStatusDotClass(s)}" aria-hidden="true"></span>
            <span class="focus-slot-label">${escapeHtml(s.name)} (${escapeHtml(dm.name)})</span>
          </button>`;
      })
      .join("");

    els.focusSlotTabs.querySelectorAll("[data-switch-focus]").forEach((b) => {
      b.addEventListener("click", () => openFocusSlot(Number(b.dataset.switchFocus)));
    });

    const s = squadUnits().find((x) => x.id === state.focusSlotId) || state.data.slots[0];
    if (!s) return;
    const external = s.provider === "claude";
    if (external) checkClaudeSession();
    const rt = s.runtime || {};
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
          <span class="status-pill status-${unitStatus(s)}">${escapeHtml(unitRole(s))}</span>
        </div>
        <dl class="unit-access unit-facts" aria-label="Datos de ${escapeHtml(s.name)}">
          <div data-fact="provider"><dt>Proveedor</dt><dd>${escapeHtml(s.personal?accounts.label(s.connector):s.provider)}</dd></div>
          <div data-fact="model"><dt>Modelo</dt><dd>${escapeHtml(dm.name)}</dd></div>
          <div data-fact="capabilities"><dt>Capacidades</dt><dd>${escapeHtml(s.personal?"Misiones, archivos, web y rutinas":s.specialty || "")}</dd></div>
          <div data-fact="status"><dt>Estado</dt><dd>${escapeHtml(unitStatus(s) === "running" ? "Activo" : unavailable(s) || statusLabel(unitStatus(s)))}</dd></div>
        </dl>
        ${accessHtml(s)}
        ${external ? `<section aria-label="Cuota de Claude Code" class="claude-quota">${claudeQuotaDetails(s.quota)}</section>` : ""}
        <div class="focus-stream" id="focusStreamBox" role="status">
          <div class="log-line kind-system">${escapeHtml(progressText(s))}</div>
        </div>
      </div>

      ${s.personal ? `<div class="focus-pane"><h3 class="panel-title">Cuenta personal</h3><p class="quiet-meta">Puede dirigir misiones y trabajar con archivos. La escritura y la navegación en misiones requieren autorización en el plan. ${s.missions?"Participación automática activada.":"Solo participa si lo seleccionas."}</p>
      <button class="btn btn-sm" type="button" data-agent-account="${s.id}">Configurar cuenta</button></div>` : external ? `<div class="focus-pane">
        <h3 class="panel-title">Workspace</h3>
        <p class="quiet-meta">Claude trabaja en la carpeta aprobada de la misión con su terminal aislado. No usa worktree ni App Preview.</p>
      </div>` : `<div class="focus-pane">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <div>
            <h3 class="panel-title">Workspace &amp; Preview</h3>
            <div class="mono-num" style="font-size:11px;color:var(--text-muted);margin-top:2px;">
              ${escapeHtml(rt.cwd || state.data.config?.default_cwd || "")}${d.branch ? ` · ${escapeHtml(d.branch)}` : ""}${d.commits ? ` · +${d.commits} commit(s)` : ""}
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <div class="mode-switch">
              <button class="mode-btn ${state.focusRightTab === "diff" ? "is-active" : ""}" type="button" aria-pressed="${state.focusRightTab === "diff"}" data-frtab="diff">Diff</button>
              <button class="mode-btn ${state.focusRightTab === "preview" ? "is-active" : ""}" type="button" aria-pressed="${state.focusRightTab === "preview"}" data-frtab="preview">App Preview</button>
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
                    <input id="focusPreviewCmd" class="field-input" aria-label="Comando de App Preview" style="flex:1;min-width:180px;" type="text" placeholder="Comando opcional (vacío = http.server en static/ · usa {PORT})" value="${escapeHtml(pv?.command || "")}">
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
            ? `<input id="focusCommitMsgInput" class="field-input" aria-label="Mensaje de commit opcional" type="text" placeholder="Mensaje de commit opcional al aplicar ...">`
            : ""
        }
        `
        }
      </div>`}
    `;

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
          showToast(`Preview iniciado en ${r.url}; puede tardar en estar disponible`);
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const pvStop = document.getElementById("focusPreviewStop");
    if (pvStop) {
      pvStop.addEventListener("click", async () => {
        try {
          await api(`/api/slots/${s.id}/preview/stop`, { method: "POST" });
          showToast("Preview detenido");
        } catch (err) {
          showToast(err.message);
        }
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

    if (activeSlot) els.focusSlotTabs.querySelector(`[data-switch-focus="${activeSlot}"]`)?.focus({preventScroll: true});
    if (activeMode) els.focusSplitContainer.querySelector(`[data-frtab="${activeMode}"]`)?.focus({preventScroll: true});
    if (activeControl) {
      const control = document.getElementById(activeControl);
      if (control) {
        control.focus({preventScroll: true});
        if (draft) {
          control.value = draft[0];
          control.setSelectionRange(draft[1], draft[2]);
        }
      }
    }

    const cleanBtn = document.getElementById("focusCleanWt");
    if (cleanBtn) {
      cleanBtn.addEventListener("click", () => cleanWorktree(s.id, refreshFocusDiff));
    }
  }

  let studioProjectList;
  function renderProjectsAndDocs() {
    if (!state.data) return;
    const proj = state.data.active_project;
    const projs = state.data.projects || [];
    const projectHeading = document.getElementById("workspaceProject");
    projectHeading.textContent = proj?.name || "";
    projectHeading.title = projectHeading.textContent;
    const projectList = JSON.stringify(projs.map(p => [p.id, p.name]));
    if (studioProjectList !== projectList) {
      const focusedProject = document.activeElement.dataset.projectId;
      studioProjectList = projectList;
      els.studioProjects.innerHTML = projs.map(p => `
        <button type="button" class="studio-project" data-project-id="${escapeHtml(p.id)}" title="${escapeHtml(p.name)}">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>
          <span>${escapeHtml(p.name)}</span>
        </button>`).join("") || "<p>Sin proyectos</p>";
      if (focusedProject) {
        const replacement = els.studioProjects.querySelector(`[data-project-id="${CSS.escape(focusedProject)}"]`);
        (replacement || document.getElementById("studioNewProjectBtn")).focus({preventScroll: true});
      }
    }
    els.studioProjects.querySelectorAll("[data-project-id]").forEach(button => {
      if (button.dataset.projectId === proj?.id) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
    });
    if (proj && els.injectContextToggle) {
      els.injectContextToggle.checked = Boolean(proj.inject_context);
    }
    document.querySelectorAll("#docTabs [data-doc]").forEach((b) => {
      const selected = b.dataset.doc === state.activeDoc;
      b.classList.toggle("is-selected", selected);
      b.setAttribute("aria-pressed", String(selected));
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
      return s;
    };

    const lines = withPlaceholders.split("\n");
    const tableCells = (line) => {
      const trimmed = line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "");
      return trimmed.split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, "|"));
    };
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

    for (let index = 0; index < lines.length; index++) {
      const trimmed = lines[index].trim();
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
      if (trimmed.includes("|") && lines[index + 1]?.includes("|")) {
        const headings = tableCells(trimmed);
        const separators = tableCells(lines[index + 1]);
        if (headings.length === separators.length && separators.every(cell => /^:?-{3,}:?$/.test(cell))) {
          closeLists();
          const alignments = separators.map(cell =>
            cell.endsWith(":") ? (cell.startsWith(":") ? "center" : "right") : "left"
          );
          const renderRow = (cells, tag) => headings.map((_, column) =>
            `<${tag}${tag === "th" ? ' scope="col"' : ""} style="text-align:${alignments[column]}">${formatInline(cells[column] || "")}</${tag}>`
          ).join("");
          htmlParts.push(`<table tabindex="0"><thead><tr>${renderRow(headings, "th")}</tr></thead><tbody>`);
          index++;
          while (lines[index + 1]?.includes("|")) {
            const row = lines[index + 1].trim();
            if (/^(?:#{1,6}\s|[-*•]\s|\d+[.)]\s)/.test(row)) break;
            htmlParts.push(`<tr>${renderRow(tableCells(row), "td")}</tr>`);
            index++;
          }
          htmlParts.push("</tbody></table>");
          continue;
        }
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
    const entries = state.data.knowledge || [];
    if (els.knowledgeCountBadge) {
      els.knowledgeCountBadge.textContent = `${entries.length} ${entries.length === 1 ? "tema" : "temas"}`;
    }
    if (!entries.length) {
      els.knowledgeList.innerHTML = `<p class="quiet-meta">Propón un tema al líder o guarda una respuesta del chat.</p>`;
    } else els.knowledgeList.innerHTML = entries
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
        els.libraryDocList.innerHTML = `<div class="quiet-meta">Sube un documento para que el líder pueda citarlo.</div>`;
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

    // Populate Identity form only when inputs aren't actively being edited
    const fill = (el, val) => {
      if (el && document.activeElement !== el) el.value = val;
    };
    fill(els.brandAppName, appName);
    fill(els.brandAppSub, appSub);
    fill(els.brandUserName, userName);
    fill(els.brandSupName, supName);
    fill(els.brandSupHandle, supHandle);

    // Render 6-unit rename table inside Supervisor view when not typing in it
    if (state.view === "supervisor" && state.settingsSubtab === "identity" &&
        els.identityUnitsGrid && !els.identityUnitsGrid.contains(document.activeElement)) {
      els.identityUnitsGrid.innerHTML = squadUnits()
        .map(
          (s) => `
            <div class="identity-unit-row">
              <strong class="mono-num" style="font-size:12px;">${escapeHtml(s.code)}</strong>
              <input class="field-input" type="text" data-id-name="${s.id}" value="${escapeHtml(s.name)}" placeholder="Nombre" aria-label="Nombre de ${escapeHtml(s.code)}">
              <input class="field-input mono-num" type="text" data-id-handle="${s.id}" value="@${escapeHtml(s.handle || `unit${s.id}`)}" placeholder="@alias" aria-label="Alias de ${escapeHtml(s.code)}">
              <input class="field-input" type="text" data-id-role="${s.id}" value="${escapeHtml(s.role)}" placeholder="Rol" aria-label="Rol de ${escapeHtml(s.code)}">
              <button class="btn btn-sm" type="button" data-save-identity="${s.id}">Guardar</button>
              ${s.personal?`<div class="account-info"><span>${escapeHtml(accounts.label(s.connector))} · ${escapeHtml(s.model||"Automático")} · ${escapeHtml(unavailable(s)||"Conectado")}</span>
              <button type="button" class="btn btn-sm" data-agent-account="${s.id}">Configurar cuenta</button></div>`:""}
            </div>`
        )
        .join("");

      els.identityUnitsGrid.querySelectorAll("[data-save-identity]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sid = Number(btn.dataset.saveIdentity);
          const name = els.identityUnitsGrid.querySelector(`[data-id-name="${sid}"]`).value.trim();
          const handle = els.identityUnitsGrid.querySelector(`[data-id-handle="${sid}"]`).value.trim();
          const role = els.identityUnitsGrid.querySelector(`[data-id-role="${sid}"]`).value.trim();
          const url = sid === 8 ? "/api/branding/claude" : sid >= 9 ? `/api/agents/${sid}` : `/api/slots/${sid}`;
          try {
            const result = await api(url, { method: "PATCH", body: JSON.stringify({ name, handle, role }) });
            els.identityUnitsGrid.querySelector(`[data-id-handle="${sid}"]`).value = "@" + result.slot.handle;
            showToast(`Identidad de ${result.slot.code} actualizada`);
          } catch (error) { showToast(error.message); }
        });
      });
    }
  }

  const CHAT_RENDER_SLICE = 24000;
  const expandedAnswers = new Map();
  async function fullAnswer(msg) {
    if (!msg.content_truncated) return msg.content || "";
    const result = await api(`/api/chat/${encodeURIComponent(msg.id)}/content?project_id=${encodeURIComponent(msg.project_id)}`);
    if (chatData().active_project.id !== msg.project_id) throw new Error("Cambió el proyecto");
    msg.content = result.content;
    msg.content_truncated = false;
    return msg.content;
  }

  function isLeaderChat(message) {
    return message.role === "leader" || (message.role === "user" && message.cognitive_mode === "HITL");
  }

  const roundBar = document.getElementById("roundBar");
  const roundStatus = document.getElementById("roundStatus");
  const approvalControl = document.getElementById("approvalControl");
  let preferredWrite = true;
  let connected = false;
  let visibleRevision;

  const chatData = () => state.general && state.data?.general_chat ? state.data.general_chat : state.data;
  const chooser=document.getElementById("agentChooser"), heading=document.getElementById("agentHeading");
  let repeatMessage=null, pickerKey="", claudeState={}, loginTimer;
  function chatAgent(id){
    return id===8?{id:8,name:state.data?.external_units?.find(u=>u.id===8)?.name || "Claude Code",model:"Claude"}:squadUnits().find(s=>s.id===id);
  }
  function ownAgent() {
    return state.general ? state.data?.general_chat?.agent_id : null;
  }
  function preference(){
    if (ownAgent()) return ownAgent();
    try {return Number(localStorage.getItem("swarm.agent."+threadKey()))||null;}catch{return null;}
  }
  function selectedAgent(){
    const f=chatData()?.orchestration;
    if(f?.busy||f?.state==="WAITING_APPROVAL")return f.leader_id;
    const choice=preference();
    if(choice)return choice;
    if(state.general)return f?.last_responder || chatData()?.chat_messages?.findLast(m=>m.role==="leader"&&m.slot_id)?.slot_id || null;
    return (f?.state==="COMPLETED" ? f.leader_id : null) ||
      [1,5,3,4,2].find(id=>chatAgent(id)&&!unavailable(chatAgent(id)))||null;
  }
  function changeScope(general){
    if(!state.data?.general_chat){setMode(general);renderFlowControls();return;}
    if(state.chatSending)return;
    const target=general?state.data.general_chat:state.data;
    if(!!state.general!==general){
      closeHistory();
      switchProjectDraft(target.active_project,target.thread_id);
      state.general=general;
      try{localStorage.setItem("swarm.chatScope",general?"general":"project");}catch{}
      renderedChat=null;
      visibleRevision=null;
    }
    setMode(general);
    renderMiniRoster();
    renderChat();
  }
  function renderAgentHeading(){
    const d=chatData(),f=d.orchestration;
    const slot=chatAgent(selectedAgent());
    const who=slot?.name||slot?.code||"Automático";
    const name=d.thread_title && d.thread_title!=="Principal"?d.thread_title:"Chat general";
    document.body.toggleAttribute("data-general",!!state.general);
    els.chatProjectBadge.textContent=state.general?who:(d.thread_title||d.active_project.name);
    els.chatProjectBadge.title=state.general?name:d.active_project.name;
    els.chatLeaderName.textContent=state.general?(name==="Chat general"||/^Chat \d+\/\d+\/\d+ \d+:/.test(name)?"Web activa":"Web · "+name):who+(d.thread_title?" · "+d.active_project.name:"");
    els.chatLeaderName.title=els.chatLeaderName.textContent;
    heading.setAttribute("aria-label",(ownAgent() ? "Chats y rutinas de " : "Elegir agente · ")+who);
    heading.disabled=!!f.busy||f.state==="WAITING_APPROVAL"||state.chatSending;
    if (state.data.general_chat) updateModelButton();
    if(state.general){
      els.chatStage.textContent=f.busy?"Consultando…":"Web activa";
    }
  }
  function selectableAgents(){
    return squadUnits().filter(s=>!s.reserved && s.provider!=="ollama" && (!s.personal || s.enabled || s.id===ownAgent()));
  }
  function renderChoices(){
    const chosen=preference();
    const rows=[...(ownAgent()?[]:[{id:0,name:"Automático"}]), ...selectableAgents()];
    document.getElementById("agentChoices").innerHTML=rows.map(s=>{
      const claude=s.id===8;
      const locked=s.personal?(s.enabled?"":"En pausa"):claude?(!claudeState.connected?"Sin conectar":""):s.id===0?"":s.id===7&&!state.general?"Solo Chat":unavailable(s)||(s.runtime?.status==="running"?"Ocupado":"");
      const model=(s.available_models||[]).find(m=>m.slug===s.model)?.display_name||s.model||"Modelo automático";
      const desc=locked||(s.personal?(state.general?"Abrir chats y rutinas · ":"Dirigir misión · ")+accounts.label(s.connector):savedTuning(s.id)?tuningLabel(s.id):s.id===0?"El Swarm elige según la disponibilidad":claude?"Cuenta de Claude":model);
      return '<button type="button" data-choose="'+s.id+'" aria-pressed="'+((chosen||0)===s.id)+'" '+(locked?"disabled":"")+'><span class="agent-monogram">'+escapeHtml(s.id?s.name.slice(0,1):"✦")+'</span><span><strong>'+escapeHtml(s.name)+'</strong><small>'+escapeHtml(desc)+'</small></span><span aria-hidden="true">'+((chosen||0)===s.id?"✓":"")+'</span></button>';
    }).join("");
    const link=document.getElementById("claudeLink");
    link.hidden=!!claudeState.connected;
    link.disabled=claudeState.installed===false||!!claudeState.pending;
    link.textContent=claudeState.pending?"Esperando inicio de sesión…":"Conectar cuenta de Claude";
    document.getElementById("claudeNote").textContent=claudeState.connected?"Claude Code conectado con tu cuenta.":claudeState.installed===false?"No se encontró Claude Code en la PC.":"La autorización de Claude se abre en el navegador de la PC. No hace falta una clave API.";
  }
  async function refreshClaude(){
    clearTimeout(loginTimer);
    try{claudeState=await api("/api/chat/claude/status");}catch{return;}
    if(!chooser.open)return;
    renderChoices();
    if(claudeState.pending)loginTimer=setTimeout(refreshClaude,4000);
  }
  function chooseAgent(msg=null){
    if(heading.disabled)return showToast("Espera a que termine la operación.");
    pickerKey=threadKey();repeatMessage=msg;
    document.getElementById("agentChooserTitle").textContent=msg?"Volver a preguntar a…":state.general?"Elegir agente":"Líder de la próxima misión";
    document.getElementById("agentChooserHint").textContent=msg?"Se reenviará este mensaje al agente que elijas.":state.general?"La selección se guarda para este chat. Todos pueden consultar la web.":"El líder prepara el plan. La ejecución sigue necesitando tu aprobación.";
    renderChoices();chooser.showModal();refreshClaude();
  }
  heading.onclick=()=>ownAgent() ? minions.open(ownAgent()) : chooseAgent();
  const tuning = document.getElementById("tuningSheet");
  const agentSelect = document.getElementById("tuneAgent");
  const modelSelect = document.getElementById("tuneModel");
  const levels = document.getElementById("tuneLevels");
  const tuneNote = document.getElementById("tuneNote");
  const applyTuning = document.getElementById("applyTuning");
  const catalogCache = new Map();
  let tuningRequest = 0, tuneKey, tuneModels = [], tuneLevel = "", tuneDefault = "";

  function tuningKey(id, key = threadKey()) {
    return "swarm.tune." + key + "." + id;
  }
  function savedTuning(id) {
    try {
      const saved = JSON.parse(localStorage.getItem(tuningKey(id)));
      if (saved && typeof saved.model === "string" && typeof saved.name === "string") return saved;
    } catch {}
    return null;
  }
  function messageOptions() {
    const id = preference(), saved = id && savedTuning(id);
    if (!saved) return {};
    return {chat_model:saved.model, ...(saved.effort ? {chat_effort:saved.effort} : {})};
  }
  function tuningLabel(id) {
    const current=chatAgent(id);
    if(current?.personal) return current.model || accounts.label(current.connector);
    const saved = id && savedTuning(id);
    if (!saved) return "Modelo · Auto";
    return saved.name.replace(/^GPT-/i,"").replace(/-Astra$/i," Astra") + " · " +
      (saved.effort ? effortLabel(saved.effort) : "Auto");
  }
  function updateModelButton() {
    const button = document.getElementById("composerModel");
    const id = preference(), name = chatAgent(id)?.name || "Automático";
    const label = tuningLabel(id);
    button.querySelector("span").textContent = label;
    button.setAttribute("aria-controls","tuningSheet");
    button.setAttribute("aria-label","Modelo y esfuerzo · " + name + " · " + label);
    button.title = "Modelo y esfuerzo · " + name + " · " + label;
    button.disabled = heading.disabled;
  }
  function showLevels(value = "") {
    const active = tuneModels.find(m => m.slug === (modelSelect.value || tuneDefault));
    const options = active?.efforts || [];
    tuneLevel = options.includes(value) ? value : "";
    levels.replaceChildren();
    levels.dataset.count = String(options.length + 1);
    for (const effort of ["", ...options]) {
      const b = document.createElement("button");
      b.type = "button";
      b.dataset.effort = effort;
      b.textContent = effort ? effortLabel(effort) : "Auto";
      b.setAttribute("aria-pressed",String(effort === tuneLevel));
      b.disabled = !options.length;
      levels.append(b);
    }
    tuneNote.textContent = !options.length ? "El modelo gestiona su propio esfuerzo." :
      tuneLevel && ["max","ultra","persistent","xhigh"].includes(tuneLevel)
        ? "Los niveles altos pueden tardar más y consumir más cuota."
        : "Se guarda para este chat en este dispositivo.";
  }
  levels.onclick = e => {
    const b = e.target.closest("button[data-effort]");
    if (!b || b.disabled) return;
    if (b.dataset.effort && !modelSelect.value) modelSelect.value = tuneDefault;
    tuneLevel = b.dataset.effort;
    showLevels(tuneLevel);
    levels.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
  };
  modelSelect.onchange = () => showLevels(modelSelect.value ? tuneLevel : "");
  async function loadTuning() {
    const id = Number(agentSelect.value), slot = chatAgent(id);
    const token = ++tuningRequest;
    applyTuning.disabled = true;
    modelSelect.disabled = true;
    modelSelect.replaceChildren(new Option("Cargando modelos…",""));
    levels.replaceChildren();
    tuneNote.textContent = "";
    document.getElementById("retryTuning").hidden = true;
    const current = () => tuning.open && token === tuningRequest && tuneKey === threadKey();
    try {
      if (!slot) throw new Error("Elige un agente disponible.");
      let models = slot.available_models;
      if (id === 7 || id === 8) {
        if (id === 8 && !claudeState.connected) {
          claudeState = await api("/api/chat/claude/status");
          if (!claudeState.connected) throw new Error("Conecta Claude Code desde el nombre del agente.");
        }
        let cached = catalogCache.get(id);
        if (!cached || Date.now() >= cached.until) {
          const data = await api("/api/chat/models/" + id);
          cached = {models:data.models, until:Date.now()+120000};
          catalogCache.set(id,cached);
        }
        models = cached.models;
      }
      if (!current()) return;
      if (!models?.length) throw new Error("No hay modelos disponibles.");
      tuneModels = models;
      const saved = savedTuning(id);
      const fallback = models.find(m => m.slug === (slot.model || slot.recommended?.model)) || models.find(m=>m.recommended) || models[0];
      tuneDefault = fallback.slug;
      modelSelect.replaceChildren(new Option("Auto · " + fallback.display_name, ""));
      for (const m of models) modelSelect.add(new Option(m.display_name,m.slug));
      const valid = saved && models.find(m => m.slug === saved.model);
      modelSelect.value = valid ? saved.model : "";
      modelSelect.disabled = false;
      showLevels(valid && saved.effort);
      if (saved && (!valid || (saved.effort && !tuneLevel)))
        tuneNote.textContent = "Cambió el catálogo. Revisa la selección antes de aplicarla.";
      applyTuning.disabled = false;
    } catch(err) {
      if (!current()) return;
      modelSelect.replaceChildren(new Option("Sin catálogo",""));
      tuneNote.textContent = err.message;
      document.getElementById("retryTuning").hidden = false;
    }
  }
  agentSelect.onchange = loadTuning;
  document.getElementById("retryTuning").onclick = loadTuning;
  function openTuning() {
    if (heading.disabled) return showToast("Espera a que termine el turno o el plan.");
    for (const el of document.querySelectorAll(".work-sheet[open]")) el.close();
    tuneKey = threadKey();
    const id = preference() || selectedAgent();
    if(chatAgent(id)?.personal) return accounts.open(chatAgent(id));
    agentSelect.replaceChildren();
    for (const s of [...selectableAgents()]) {
      if (s.personal || (ownAgent() && s.id !== ownAgent())) continue;
      const why = s.id===8 ? "" : s.id===7 && !state.general ? "Solo Chat" :
        unavailable(s) || (s.runtime?.status==="running" ? "Ocupado" : "");
      const option = new Option(s.name + (why ? " · " + why : ""),String(s.id));
      option.disabled = Boolean(why);
      agentSelect.add(option);
    }
    const enabled = [...agentSelect.options].filter(o=>!o.disabled);
    agentSelect.value = (enabled.find(o=>Number(o.value)===id) || enabled[0])?.value || "";
    tuning.showModal();
    tuning.scrollTop = 0;
    loadTuning();
  }
  applyTuning.onclick = () => {
    if (applyTuning.disabled) return;
    if (tuneKey !== threadKey() || heading.disabled) {
      tuning.close();
      return showToast("Cambió la conversación. Vuelve a elegir.");
    }
    const id = Number(agentSelect.value);
    const chosen = tuneModels.find(m=>m.slug===modelSelect.value);
    try {
      if (chosen) localStorage.setItem(tuningKey(id),JSON.stringify({
        model:chosen.slug, name:chosen.display_name, effort:tuneLevel,
      }));
      else localStorage.removeItem(tuningKey(id));
      localStorage.setItem("swarm.agent."+tuneKey,String(id));
    } catch {return showToast("No pude guardar el cambio en este dispositivo.");}
    tuning.close();
    renderAgentHeading();
    showToast(chatAgent(id).name + " · " + (chosen ? tuningLabel(id) : "Automático"));
  };
  document.querySelectorAll('[data-panel="modelSheet"]').forEach(button=>{
    if (button.id === "globalModels") return;
    button.addEventListener("click",e=>{
      if (!state.data?.general_chat) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      openTuning();
    },true);
  });
  document.getElementById("claudeLink").onclick=async e=>{
    e.target.disabled=true;
    try{
      await studioAttachmentSession();
      claudeState=await api("/api/chat/claude/login",{method:"POST"});
      renderChoices();loginTimer=setTimeout(refreshClaude,3000);
    }catch(err){showToast(err.message);e.target.disabled=false;}
  };
  chooser.addEventListener("close",()=>clearTimeout(loginTimer));
  document.getElementById("agentChoices").onclick=async e=>{
    const b=e.target.closest("[data-choose]");
    if(!b||b.disabled)return;
    const msg=repeatMessage;
    chooser.close();
    if(pickerKey!==threadKey()||heading.disabled)return showToast("Cambió el chat o la tarea.");
    if(msg&&(els.chatInput.value.trim()||state.chatAttachments.length||pendingChatSend(pickerKey)))return showToast("Conservé tu borrador. Envíalo o vacíalo antes de repetir.");
    const id=Number(b.dataset.choose);
    if(state.general && chatAgent(id)?.personal && ownAgent()!==id) return minions.open(id);
    if (ownAgent() && id !== ownAgent()) {
      if (!msg || !id) return showToast("Abre otro minion para cambiar de conversación.");
      try {
        const text = await fullAnswer(msg);
        if (pickerKey !== threadKey() || els.chatInput.value || state.chatAttachments.length) return;
        await enterMinion(id, "", odyssey.defaultChatTitle());
        if (ownAgent() !== id) return;
        els.chatInput.value = text;
        autoResizeChatInput();
        renderFlowControls();
        await sendStudioChat();
      } catch (error) { showToast(error.message); }
      return;
    }
    try{localStorage.setItem("swarm.agent."+pickerKey,String(id));}catch{return showToast("No pude guardar la selección.");}
    renderAgentHeading();
    if(!msg)return;
    try{
      const key=threadKey(), text=await fullAnswer(msg);
      if(key!==threadKey()||els.chatInput.value||state.chatAttachments.length||heading.disabled)return;
      els.chatInput.value=text;autoResizeChatInput();renderFlowControls();
      await sendStudioChat();
    }catch(err){showToast(err.message);}
  };

  function threadKey(project = chatData()?.active_project, thread = chatData()?.thread_id) {
    return thread && thread !== "main" ? project?.id + ":" + thread : project?.id;
  }
  const chatMode = document.getElementById("chatMode");
  const chatOnly = () => chatMode.getAttribute("aria-pressed") === "false";
  const setMode = (chat) => {
    chatMode.textContent = chat ? "Chat" : "Agente";
    chatMode.setAttribute("aria-pressed", String(!chat));
    chatMode.title = chat ? "Conversar sin ejecutar tareas" : "Proponer un plan que requiere aprobación";
    chatMode.setAttribute("aria-label", "Modo " + chatMode.textContent + ", cambiar a " + (chat ? "Agente" : "Chat"));
  };
  chatMode.onclick = () => {
    changeScope(!chatOnly());
    showToast(chatOnly() ? "Chat · Puedes adjuntar fotos y documentos" : "Agente · El plan requiere tu aprobación");
  };
  function renderFlowControls() {
    const flow = chatData()?.orchestration;
    const waiting = flow?.state === "WAITING_APPROVAL";
    const open = !!flow?.chatting || waiting || ["PLANNING", "DEBATING", "EXECUTING"].includes(flow?.state);
    const locked = !connected || !flow || state.chatSending || flow.busy || (open && !waiting);
    const revision = JSON.stringify([chatData()?.active_project?.id, flow?.plan?.plan_id, flow?.revision, open]);
    if (visibleRevision !== revision) {
      visibleRevision = revision;
      els.chatAdminChk.checked = open && Boolean(flow.allow_admin);
      els.chatNetworkChk.checked = open ? Boolean(flow.allow_network) : false;
      els.chatAllowWriteChk.checked = open ? Boolean(flow.allow_write) : preferredWrite;
    }
    if (!open) els.chatAllowWriteChk.checked = preferredWrite;
    if (!els.chatAllowWriteChk.checked) els.chatNetworkChk.checked = false;
    if (!els.chatAllowWriteChk.checked) els.chatAdminChk.checked = false;
    const changedPermission = waiting && (Boolean(flow.allow_admin) !== els.chatAdminChk.checked || Boolean(flow.allow_write) !== els.chatAllowWriteChk.checked ||
      Boolean(flow.allow_network) !== els.chatNetworkChk.checked);
    const pending = pendingChatSend(threadKey());
    if (state.data?.general_chat) setMode(!!state.general);
    else if (open) setMode(!!flow.chatting);
    chatMode.disabled = locked || open || !!pending;
    document.getElementById("composerPermissions").hidden = chatOnly();
    const hasDraft = Boolean(els.chatInput.value.trim() || state.chatAttachments.length || pending);
    const filesReady = state.chatAttachments.every(file => file.status === "ready");

    const stage = !connected ? "Conectando" : flow?.chatting ? "Consultando" : waiting && flow.busy ? "Ajustando el plan" :
      phases[flow?.state] || "Sin conexión";
    const tasks = flow?.plan?.tasks || [];
    const stageLabel = connected && flow?.state === "COMPLETED" && flow.error
      ? "Última misión · Revisar" : connected && tasks.length
      ? `${stage} · ${tasks.filter(task => task.status === "done").length}/${tasks.length}`
      : stage;
    if (els.chatStage.textContent !== stageLabel) els.chatStage.textContent = stageLabel;
    const status = flow?.busy ? "running" : flow?.error ? "error" : flow?.state === "COMPLETED" ? "done" : "idle";
    els.chatStage.className = "status-pill status-" + status;
    const resume = document.getElementById("resumeMission");
    resume.hidden = !!state.general || !flow?.can_resume || flow.state!=="COMPLETED";
    resume.disabled = locked;
    const rollback = document.getElementById("rollbackMission");
    rollback.hidden = !!state.general || !flow?.can_rollback || flow.state!=="COMPLETED";
    rollback.disabled = locked;
    roundBar.hidden = !open;
    roundBar.dataset.active = String(waiting);
    roundStatus.textContent = waiting
      ? changedPermission ? "Envía el cambio de permisos" : "V" + flow.revision + " · " + (flow.allow_write ? (flow.allow_network ? "Edición + red" : "Edición") : "Solo lectura")
      : flow?.chatting ? "Conversando…" : flow?.state === "EXECUTING" ? "Plan aprobado" : "Sin ejecutar tareas";
    const mobileApproval = document.getElementById("mobileAuthorization");
    mobileApproval.hidden = !(flow?.admin_pending && flow.state === "EXECUTING" &&
      location.protocol === "https:" && location.hostname.endsWith(".trycloudflare.com"));
    if (!mobileApproval.hidden) roundStatus.textContent = "Administrador";
    approvalControl.hidden = !waiting || flow.busy || !flow.plan;
    els.approvePlan.disabled = locked || approvalControl.hidden || hasDraft || changedPermission;
    els.approvePlan.title = changedPermission ? "Envía el cambio de permiso para revisar el plan" :
      hasDraft ? "Envía o elimina el borrador antes de aprobar" : "Aprobar la versión mostrada";
    els.cancelPlan.disabled = !connected || state.chatSending || !open;
    els.chatSend.disabled = pending ? !connected || state.chatSending : locked || !filesReady;
    const sendLabel = state.chatSending ? "Enviando…" : pending ? "Reintentar envío" : "Enviar";
    document.getElementById("chatSendLabel").textContent = sendLabel;
    els.chatSend.title = sendLabel;
    els.chatSend.setAttribute("aria-busy", String(state.chatSending));
    els.chatInput.readOnly = Boolean(pending) || state.chatSending;
    els.chatAllowWriteChk.disabled = locked || Boolean(pending);
    els.chatAdminChk.disabled = els.chatNetworkChk.disabled = els.chatAllowWriteChk.disabled || !els.chatAllowWriteChk.checked;
    els.chatAttachBtn.disabled = locked || Boolean(pending);
    els.chatAttachBtn.title = "Adjuntar archivos";
    els.chatImgStrip.inert = Boolean(pending) || state.chatSending;
    els.cancelPlan.disabled ||= Boolean(pending);
    document.getElementById("clearChatBtn").disabled = locked || open || Boolean(pending);
    document.getElementById("inspectGuide").textContent = flow?.skill_install?.full ? "Ver paquete" : "Revisar guía";
    if (waiting && flow.skill_install && !hasDraft) {
      els.chatInput.readOnly = true;
      els.chatAttachBtn.disabled = els.chatSend.disabled = true;
    }
    els.chatInput.placeholder = waiting
      ? flow.skill_install?.full ? "Ver paquete…" : flow.skill_install ? "Revisa la guía…" : changedPermission ? "Indica el cambio…" : "Pide cambios…"
      : open ? "Trabajando…" : "Escribe un mensaje…";
    updateChatWriteLabel();
    workbench.controls();
    studioPlus.sync();
    if(state.data) renderAgentHeading();
  }

  document.getElementById("resumeMission").onclick = async event => {
    const data = chatData(), flow = data?.orchestration, button=event.currentTarget;
    if(state.general || flow?.busy || !flow?.can_resume || button.disabled)return;
    const request = {project_id:data.active_project.id,thread_id:data.thread_id||"main",plan_id:flow.plan.plan_id,revision:flow.revision};
    button.disabled=true;
    try {
      await studioAttachmentSession();
      await api("/api/orchestration/resume",{method:"POST",body:JSON.stringify(request)});
      document.getElementById("chatOptions").close();
      showToast("Revisa la nueva versión antes de aprobar");
    } catch(err){showToast(err.message);}
    finally {renderFlowControls();}
  };
  document.getElementById("rollbackMission").onclick = async event => {
    const data = chatData(), flow = data?.orchestration, button = event.currentTarget;
    if (state.general || flow?.busy || !flow?.can_rollback || button.disabled) return;
    const request = {project_id:data.active_project.id, thread_id:data.thread_id||"main",
      plan_id:flow.plan.plan_id, revision:flow.revision};
    if(!window.confirm("¿Restaurar el respaldo de " + (flow.applied || "los") + " archivos de la última misión? Si hay cambios posteriores se detendrá la reversión."))return;
    button.disabled=true;
    try {
      await studioAttachmentSession();
      await api("/api/orchestration/rollback",{method:"POST",body:JSON.stringify(request)});
      document.getElementById("chatOptions").close();
      showToast("Respaldo restaurado");
    } catch (err) {showToast(err.message);}
    finally {renderFlowControls();}
  };
  els.cancelPlan.addEventListener("click", async () => {
    if (els.cancelPlan.disabled) return;
    const project_id = chatData().active_project.id;
    state.chatSending = true;
    renderFlowControls();
    try {
      const result = await api("/api/orchestration/cancel", { method: "POST", body: JSON.stringify({ project_id }) });
      showToast(result.cancelled === false ? "Ya no hay un plan en curso" : "Plan cancelado");
    } catch (error) { showToast(error.message); }
    finally {
      state.chatSending = false;
      renderFlowControls();
    }
  });
  document.getElementById("showPlanBtn").addEventListener("click", () => switchView("kanban"));
  document.getElementById("showProgressBtn").addEventListener("click", () => {
    switchSquadSubtab("units");
    switchView("squad");
  });
  document.getElementById("openLeaderChat").addEventListener("click", () => {if(state.general)changeScope(false);switchView("chat");});

  function chatAuthor(message) {
    const author = chatAgent(message.slot_id);
    return message.slot_id===8?chatAgent(8).name:author?.name || author?.code || "Líder";
  }

  let messageMenuTrigger = null;
  let renderedChat = null;
  let olderChat = null;

  async function loadOlderChat(button, before) {
    const key = threadKey();
    const params = new URLSearchParams({
      project_id: chatData().active_project.id, thread_id: chatData().thread_id || "main", before,
    });
    button.disabled = true;
    try {
      const page = await api("/api/odyssey/thread?" + params);
      if (threadKey() !== key || !button.isConnected) return;
      const previousHeight = els.chatFeed.scrollHeight;
      const previousTop = els.chatFeed.scrollTop;
      olderChat = { messages: [...page.messages, ...(olderChat?.messages || [])], more: page.has_more };
      renderChat();
      els.chatFeed.scrollTop = previousTop + els.chatFeed.scrollHeight - previousHeight;
      state.chatPinnedBottom = isChatNearBottom();
    } catch (error) {
      showToast(error.message);
    } finally {
      button.disabled = false;
    }
  }

  function closeMessageMenu(restoreFocus = false) {
    if (!messageMenuTrigger) return;
    const trigger = messageMenuTrigger;
    messageMenuTrigger = null;
    trigger.nextElementSibling.hidePopover();
    trigger.setAttribute("aria-expanded", "false");
    if (restoreFocus) trigger.focus({ preventScroll: true });
  }

  function openMessageMenu(trigger) {
    const wasOpen = messageMenuTrigger === trigger;
    closeMessageMenu(wasOpen);
    if (wasOpen) return;
    const menu = trigger.nextElementSibling;
    menu.showPopover();
    positionMessageMenu(trigger);
    messageMenuTrigger = trigger;
    trigger.setAttribute("aria-expanded", "true");
    menu.querySelector("button").focus({ preventScroll: true });
  }

  function positionMessageMenu(trigger) {
    const menu = trigger.nextElementSibling;
    const anchor = trigger.getBoundingClientRect();
    const box = menu.getBoundingClientRect();
    const viewport = document.documentElement;
    const gap = 6;
    const left = Math.max(gap, Math.min(anchor.right - box.width, viewport.clientWidth - box.width - gap));
    const below = anchor.bottom + gap;
    const above = anchor.top - box.height - gap;
    const feed = els.chatFeed.getBoundingClientRect();
    const fitsBelow = below + box.height <= Math.min(feed.bottom, viewport.clientHeight) - gap;
    const top = fitsBelow || above < Math.max(feed.top, 0) + gap ? below : above;
    menu.style.left = left + "px";
    menu.style.top = Math.max(gap, Math.min(top, viewport.clientHeight - box.height - gap)) + "px";
  }

  document.addEventListener("pointerdown", event => {
    if (messageMenuTrigger && !messageMenuTrigger.parentElement.contains(event.target)) closeMessageMenu();
  });
  els.chatFeed.addEventListener("focusout", event => {
    if (messageMenuTrigger && !messageMenuTrigger.parentElement.contains(event.relatedTarget)) closeMessageMenu();
  });
  els.chatFeed.addEventListener("keydown", event => {
    if (!messageMenuTrigger) return;
    const menu = messageMenuTrigger.nextElementSibling;
    const options = [...menu.querySelectorAll("button")];
    const index = options.indexOf(event.target);
    if (event.key === "Escape") {
      event.preventDefault();
      closeMessageMenu(true);
    } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1 :
        (index + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length;
      options[next].focus();
    }
  });
  window.addEventListener("resize", () => closeMessageMenu(true));
  els.chatFeed.addEventListener("scroll", () => {
    if (!messageMenuTrigger) return;
    const anchor = messageMenuTrigger.getBoundingClientRect();
    const feed = els.chatFeed.getBoundingClientRect();
    if (anchor.bottom <= feed.top || anchor.top >= feed.bottom) closeMessageMenu(true);
    else positionMessageMenu(messageMenuTrigger);
  }, { passive: true });

  function isRaster(file) {
    return /\.(?:png|jpe?g|webp|gif|bmp|tiff?|ico)$/i.test(file.name || "");
  }

  els.chatFeed.addEventListener("error", event => {
    const img = event.target;
    if (img.matches?.("[data-preview-fallback]")) {
      const link = img.closest("a");
      if (link) {
        const notice = document.createElement("small");
        notice.className = "chat-preview-notice";
        notice.textContent = "Vista previa no disponible en esta sesión.";
        link.replaceWith(notice);
      }
    }
  }, true);
  els.chatImgStrip.addEventListener("error", event => {
    if (event.target.matches?.(".chat-draft-preview")) event.target.remove();
  }, true);

  function renderChat() {
    if (!state.data || !els.chatFeed) return;
    const b = state.data.config?.branding || {};
    const userName = b.user_name || "Eter";
    const project = chatData().active_project;
    renderFlowControls();
    const projectName = [project?.name || "Sin proyecto",chatData().thread_title].filter(Boolean).join(" · ");
    const flow = chatData().orchestration;
    const latest = chatData().chat_messages || [];
    const merged = new Map([...(olderChat?.messages || []), ...latest].map(m => [m.id, m]));
    const msgs = [...merged.values()].filter(m =>
      m.project_id === project?.id && (chatData().thread_recovered || isLeaderChat(m)));
    const hasMore = olderChat?.more ?? chatData().chat_has_more;
    const oldest = merged.values().next().value;

    for (const id of expandedAnswers.keys()) {
      if (!msgs.some(m => m.id === id)) expandedAnswers.delete(id);
    }
    if (!msgs.length && !hasMore) {
      closeMessageMenu();
      renderedChat = null;
      if (!els.chatFeed.querySelector(".chat-empty-state") || els.chatFeed.dataset.welcome !== projectName) {
        els.chatFeed.dataset.welcome = projectName;
        els.chatFeed.innerHTML = workbench.welcome();
      }
      workbench.mount();
      state.chatPinnedBottom = true;
      state.restoreChatPosition = false;
      updateChatJumpButton();
      return;
    }

    const olderButton = hasMore && oldest ? '<button class="btn btn-sm" type="button" data-chat-older>Cargar mensajes anteriores</button>' : "";
    const savedHtml = olderButton + msgs
      .map((m, index) => {
        const content = m.content || "";
        const long = m.content_truncated || content.length > CHAT_RENDER_SLICE;
        const opened = expandedAnswers.get(m.id);
        const isUser = m.role === "user";
        const suggestions = isUser ? [] : [...content.matchAll(/^\/instalar[ \t]+((?:local:)?[\w.-]{1,100}|https:\/\/github\.com\/[\w./-]{1,480})[ \t]*$/gm)];
        const visible = suggestions.reduce((text, [command]) => text.replace(command, ""),content).trim();
        const body = long ? `<span class="live-plain">${escapeHtml(opened || content.slice(0, CHAT_RENDER_SLICE))}</span>` : renderMarkdown(visible);
        const header = isUser ? `Tú (${userName})` : chatAuthor(m);
        const canPin = !state.general && !isUser && Boolean(content.trim() || m.content_truncated);
        const canLearn = canPin && !m.learned_id;
        const menuId = `chat-message-menu-${index}`;
        const suggestedSkills = suggestions.map(([,source]) =>
          `<button type="button" class="skill-suggestion" data-suggest-skill="${escapeHtml(source)}">Revisar skill · ${escapeHtml(source.split("/").pop())}</button>`
        ).join("");
        const sources = Array.isArray(m.sources) ? m.sources : [];
        const sourcesHtml = sources.length
          ? `<div class="chat-sources-strip">${sources
              .map(
                (src, idx) =>
                  `<a class="chat-source-link" href="${escapeHtml(/^https?:\/\//i.test(src.url) ? src.url : "#")}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(src.title || src.url || "")}">[${idx + 1}] ${escapeHtml(src.title || src.url || "Fuente")}</a>`
              )
              .join("")}</div>`
          : "";
        const imgs = Array.isArray(m.images) ? m.images : [];
        const imgsHtml = imgs.length
          ? `<div class="chat-bubble-images">${imgs
              .map((p) => {
                const fname = String(p).split("/").pop();
                const url = fname.startsWith("odyssey:") ?
                  `/api/odyssey/image/${encodeURIComponent(fname.slice(8))}?project_id=${encodeURIComponent(project.id)}` :
                  `/api/uploads/${encodeURIComponent(fname)}`;
                return `<a href="${url}" target="_blank" rel="noopener noreferrer"><img class="chat-bubble-img" src="${url}" alt="Captura adjunta"></a>`;
              })
              .join("")}</div>`
          : "";
        const attachmentImagesHtml = ["attachments", "deliveries"].flatMap(kind =>
          (m[kind] || []).filter(isRaster).map(file => {
            const url = `/api/chat/${kind}/${encodeURIComponent(file.id)}/preview`+(state.general?"?general=true":"");
            const name = escapeHtml(file.name);
            return `<a class="chat-preview-link" href="${url}" target="_blank" rel="noopener" aria-label="Ampliar ${name}">
              <img class="chat-bubble-img" src="${url}${state.general?"&":"?"}small=true" loading="lazy" decoding="async" alt="${name}" data-preview-fallback>
            </a>`;
          })
        ).join("");
        const filesHtml = (m.attachments || []).map(file =>
          `<a class="chat-source-link" href="/api/chat/attachments/${encodeURIComponent(file.id)}/file${state.general?"?general=true":""}" download>${escapeHtml(file.name)}</a>`
        ).join("");
        const deliveriesHtml = (Array.isArray(m.deliveries) ? m.deliveries : []).map(file => {
          const size = Number(file.size);
          const readableSize = Number.isFinite(size) && size >= 0
            ? (size < 1024 ? `${size} B` : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / (1024 * 1024)).toFixed(1)} MB`)
            : "";
          return `<a class="chat-delivery" href="/api/chat/deliveries/${encodeURIComponent(file.id)}/file${state.general?"?general=true":""}" download aria-label="Descargar ${escapeHtml(file.name)}${readableSize ? `, ${readableSize}` : ""}">
            <svg class="chat-delivery-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M12 3v12m0 0 4-4m-4 4-4-4M5 17v3h14v-3"/></svg>
            <span class="chat-delivery-name">${escapeHtml(file.name)}</span>${readableSize ? `<span class="chat-delivery-size">${readableSize}</span>` : ""}
          </a>`;
        }).join("");
        return `
          <article class="chat-bubble ${isUser ? "is-user" : ""} ${isUser ? "" : "is-supervisor"}">
            <div class="chat-bubble-meta">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="color:${isUser ? "inherit" : "var(--accent-2)"};">${escapeHtml(header)}</strong>
                ${sources.length ? `<span class="status-pill status-done">Web · ${sources.length} ${sources.length === 1 ? "fuente" : "fuentes"}</span>` : ""}
                ${m.learned_id ? `<span class="status-pill status-running">Memoria A-MEM</span>` : ""}
              </div>
              <div class="chat-bubble-actions">
                <span>${new Date((m.created_at || 0) * 1000).toLocaleTimeString("es-MX",{hour:"2-digit",minute:"2-digit"})}</span>
                ${canPin ? `<div class="chat-message-actions">
                  <button class="btn chat-message-toggle" type="button" aria-label="Acciones del mensaje de ${escapeHtml(header)}"
                    aria-haspopup="menu" aria-expanded="false" aria-controls="${menuId}" data-message-menu="${escapeHtml(m.id)}">
                    <span aria-hidden="true">⋯</span>
                  </button>
                  <div id="${menuId}" class="chat-message-menu" popover="manual" role="menu" aria-label="Acciones del mensaje">
                    ${canLearn ? `<button role="menuitem" tabindex="-1" type="button" data-learn-msg="${escapeHtml(m.id)}">Guardar conocimiento</button>` : ""}
                    <button role="menuitem" tabindex="-1" type="button" data-pin-msg="${escapeHtml(m.id)}">Fijar en DECISIONS.md</button>
                  </div>
                </div>` : ""}
              </div>
            </div>
            <div class="chat-bubble-body">${body}</div>
            ${long ? `<button class="btn btn-sm btn-ghost" data-chat-more="${escapeHtml(m.id)}" type="button">${opened ? "Contraer" : "Mostrar respuesta completa"}</button>
            <button class="btn btn-sm btn-ghost" data-chat-copy="${escapeHtml(m.id)}" type="button">Copiar texto completo</button>` : ""}
            ${imgsHtml}${attachmentImagesHtml ? `<div class="chat-bubble-images">${attachmentImagesHtml}</div>` : ""}
            ${filesHtml ? `<div class="chat-sources-strip">${filesHtml}</div>` : ""}
            ${deliveriesHtml ? `<div class="chat-deliveries" aria-label="Archivos entregados">${deliveriesHtml}</div>` : ""}
            ${sourcesHtml}${suggestedSkills}
            ${state.general&&isUser&&!m.attachments?.length?`<button class="ask-again" type="button" data-again="${escapeHtml(m.id)}">Preguntar a otro agente ↗</button>`:""}
          </article>`;
      })
      .join("");

    if (savedHtml === renderedChat && !state.restoreChatPosition) {
      workbench.mount();
      return;
    }
    const focusedMenu = document.activeElement?.closest(".chat-message-actions");
    const focusedMessageId = focusedMenu?.querySelector("[data-message-menu]").dataset.messageMenu;
    closeMessageMenu();

    const restore = state.restoreChatPosition;
    const savedPosition = state.chatPositions.get(threadKey());
    const prevScrollTop = restore ? savedPosition || 0 : els.chatFeed.scrollTop;
    const wasVisible = state.view === "chat" && els.chatFeed.clientHeight > 0;
    const shouldPin = restore ? savedPosition == null : !wasVisible || state.chatPinnedBottom || isChatNearBottom();
    state.restoreChatPosition = false;
    state.chatPinnedBottom = shouldPin;

    els.chatFeed.innerHTML = savedHtml;
    renderedChat = savedHtml;
    const older = els.chatFeed.querySelector("[data-chat-older]");
    if (older) older.addEventListener("click", () => loadOlderChat(older, oldest.id));
    workbench.mount();
    els.chatFeed.querySelectorAll("[data-message-menu]").forEach(trigger => {
      trigger.addEventListener("click", () => openMessageMenu(trigger));
      if (trigger.dataset.messageMenu === focusedMessageId) trigger.focus({ preventScroll: true });
    });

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

    els.chatFeed.querySelectorAll("[data-chat-more], [data-chat-copy]").forEach(button => {
      button.addEventListener("click", async () => {
        const msg = msgs.find(m => m.id === (button.dataset.chatMore || button.dataset.chatCopy));
        if (!msg) return;
        button.disabled = true;
        try {
          const text = await fullAnswer(msg);
          if (button.dataset.chatCopy) {
            await navigator.clipboard.writeText(text);
            showToast("Texto completo copiado");
          } else {
            if (expandedAnswers.has(msg.id)) expandedAnswers.delete(msg.id);
            else {
              expandedAnswers.clear();
              expandedAnswers.set(msg.id, text);
            }
            renderChat();
          }
        } catch (err) {
          showToast(err.message || "No se pudo leer la respuesta");
        } finally {
          button.disabled = false;
        }
      });
    });

    els.chatFeed.querySelectorAll("[data-again]").forEach(b=>b.onclick=()=>chooseAgent(msgs.find(m=>m.id===b.dataset.again)));
    els.chatFeed.querySelectorAll("[data-pin-msg], [data-learn-msg]").forEach(button => {
      button.addEventListener("click", async () => {
        const pin = Boolean(button.dataset.pinMsg);
        const msg = msgs.find(item => item.id === (pin ? button.dataset.pinMsg : button.dataset.learnMsg));
        if (!msg) return;
        closeMessageMenu(true);
        try {
          const content = await fullAnswer(msg);
          if (state.data.active_project.id !== msg.project_id) throw new Error("Cambió el proyecto");
          if (pin) {
            await api("/api/chat/pin-decision", {
              method: "POST",
              body: JSON.stringify({ title: chatAuthor(msg), content }),
            });
            showToast("Guardado en DECISIONS.md del proyecto");
          } else {
            const topic = content.split("\n")[0].replace(/[#*`]/g, "").trim().slice(0, 90) || "Conocimiento de chat";
            await api("/api/knowledge", {
              method: "POST",
              body: JSON.stringify({ topic, summary: content, sources: msg.sources || [], tags: "chat", origin: "user-pin" }),
            });
            showToast("Guardado en Conocimiento del proyecto (KNOWLEDGE.md)");
          }
        } catch (error) {
          showToast(error.message);
        }
      });
    });
  }

  let phaseUsageProject = null;
  let phaseUsageRequest = 0;
  async function refreshPhaseUsage() {
    const body = document.getElementById("phaseUsageRows");
    const status = document.getElementById("phaseUsageStatus");
    const project = state.data?.active_project?.id;
    if (!body || !status || !project) return;
    const request = ++phaseUsageRequest;
    phaseUsageProject = project;
    status.textContent = "Consultando mediciones…";
    try {
      const data = await api("/api/usage/phases?project_id=" + encodeURIComponent(project));
      if (request !== phaseUsageRequest || state.data?.active_project?.id !== project) return;
      const labels = {planning:"Planificación", review:"Revisión", consolidation:"Consolidación", revision:"Cambios del usuario", execution:"Ejecución", synthesis:"Síntesis", chat:"Chat", research:"Investigación"};
      const fmt = n => n === null || n === undefined ? "—" : Number(n).toLocaleString();
      const metric = (g, key) => fmt(g[key]) + (g[key] !== null && (g.metric_coverage?.[key] || 0) < g.attempts ? "*" : "");
      body.innerHTML = data.groups.map(g => `<tr>
        <td>${escapeHtml(labels[g.phase] || g.phase)}</td><td>${escapeHtml(g.provider)}</td>
        <td>${fmt(g.attempts)} / ${fmt(g.failed_attempts)}</td><td>${fmt(g.measured_attempts)} / ${fmt(g.attempts)}</td>
        <td>${metric(g, "input_tokens")}</td><td>${metric(g, "cached_input_tokens")} / ${metric(g, "cache_write_input_tokens")}</td>
        <td>${metric(g, "output_tokens")}</td><td>${metric(g, "reasoning_output_tokens")}</td></tr>`).join("");
      status.textContent = data.groups.length ? "Mediciones del proyecto. * indica un subtotal con cobertura incompleta." : "Todavía no hay llamadas medidas para este proyecto.";
    } catch (_) { if (request === phaseUsageRequest && state.data?.active_project?.id === project) status.textContent = "No se pudo consultar el consumo. Vuelve a actualizar."; }
  }
  document.getElementById("refreshPhaseUsage")?.addEventListener("click", refreshPhaseUsage);
  document.getElementById("phaseUsagePanel")?.addEventListener("toggle", event => {
    if (event.target.open) refreshPhaseUsage();
  });

  function renderQuotas() {
    if (!state.data || !els.quotasSummaryGrid || !els.ocModelsTbody) return;
    if (phaseUsageProject !== state.data.active_project?.id) {
      phaseUsageProject = state.data.active_project?.id;
      phaseUsageRequest += 1;
      const rows = document.getElementById("phaseUsageRows");
      const status = document.getElementById("phaseUsageStatus");
      if (rows) rows.innerHTML = "";
      if (status) status.textContent = "Actualiza para consultar el consumo de este proyecto.";
      if (document.getElementById("phaseUsagePanel")?.open) refreshPhaseUsage();
    }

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

    checkClaudeSession();
    const claude = state.data.external_units?.find(u => u.provider === "claude");
    const codexSlots = slots.filter((s) => s.provider === "codex");

    els.quotasSummaryGrid.innerHTML = `
      ${claude ? `<div class="quota-summary-card"><h3 class="panel-title">${escapeHtml(claude.name)}</h3>${claudeQuotaDetails(claude.quota)}</div>` : ""}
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

  function renderActivePanel() {
    if (!state.data) return;
    switch (state.view) {
      case "squad":
        return state.squadSubtab === "units" ? renderSquad() : renderQuotas();
      case "chat":
        return renderChat();
      case "docs":
        renderMemory();
        return renderKnowledge();
      case "focus":
        return renderFocus();
      case "missions":
        if (state.missionSubtab === "compare") return renderCompare();
        return renderKanban();
      case "supervisor":
        renderMobileAccess();
        if (state.settingsSubtab === "identity") renderBranding();
        if (state.settingsSubtab === "history") renderHistory();
        break;
    }
  }

  function renderAll() {
    if (!state.data) return;
    applyTheme(state.data.config?.theme, state.data.eter_theme, state.data.config?.custom_theme);
    if (state.view !== "supervisor" || state.settingsSubtab !== "identity") renderBranding();
    renderProjectsAndDocs();
    syncProjectDefaults();
    renderTelemetry();
    renderMiniRoster();
    renderActivePanel();
    if (document.getElementById("quotaSheet")?.open) workbench.refreshQuotas();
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
      if (state.view !== "chat" || !state.chatPinnedBottom) return;
      els.chatFeed.scrollTop = els.chatFeed.scrollHeight;
      updateChatJumpButton();
    };
    snap();
    requestAnimationFrame(() => {
      snap();
      requestAnimationFrame(snap);
    });
  }

  function updateSelection(selector, key, value) {
    document.querySelectorAll(selector).forEach(button => {
      const selected = button.dataset[key] === value;
      button.classList.toggle("is-active", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
  }

  function switchSquadSubtab(tab) {
    state.squadSubtab = tab;
    updateSelection("[data-squad-subtab]", "squadSubtab", tab);
    ["units", "quotas"].forEach((k) => {
      const panel = document.getElementById(`subtab-squad-${k}`);
      if (panel) panel.classList.toggle("is-visible", k === tab);
    });
    if (state.view === "squad") renderActivePanel();
  }

  function switchMissionSubtab(tab) {
    state.missionSubtab = tab;
    updateSelection("[data-mission-subtab]", "missionSubtab", tab);
    ["kanban", "compare"].forEach((k) => {
      const panel = document.getElementById(`subtab-mission-${k}`);
      if (panel) panel.classList.toggle("is-visible", k === tab);
    });
    if (state.view === "missions") {
      renderActivePanel();
      if (tab === "compare") refreshDiffs();
    }
  }

  function renderMobileAccess() {
    const remote = location.protocol === "https:" && location.hostname.endsWith(".trycloudflare.com");
    const flow = state.data?.orchestration;
    const pending = flow?.admin_pending && flow.state === "EXECUTING";
    document.getElementById("mobileHint").textContent = pending ? "Autorización pendiente" : "Conexión y autorizaciones";
    document.getElementById("accessDescription").textContent = remote ?
      "Estás en el acceso remoto de Swarm." : "Para autorizar desde el celular, abre el enlace HTTPS del acceso móvil de Swarm e inicia sesión.";
    document.getElementById("approvalDescription").textContent = pending ?
      "Hay una solicitud pendiente. Revisa la orden antes de autorizarla." : "Sin autorizaciones pendientes.";
    document.getElementById("settingsApproval").hidden = !(remote && pending);
  }

  const settingsBack = document.getElementById("settingsBack");
  settingsBack.onclick = () => switchSettingsSubtab("menu");
  function switchSettingsSubtab(tab) {
    const previous = state.settingsSubtab;
    document.getElementById("settingsMenu").hidden = tab !== "menu";
    settingsBack.hidden = tab === "menu";
    state.settingsSubtab = tab;
    updateSelection("[data-settings-subtab]", "settingsSubtab", tab);
    ["identity", "themes", "bridge", "history", "mobile", "project", "remote"].forEach((k) => {
      const panel = document.getElementById(`subtab-settings-${k}`);
      if (panel) panel.classList.toggle("is-visible", k === tab);
    });
    if (state.view === "supervisor") {
      renderActivePanel();
      document.getElementById("mainContent").scrollTop = 0;
      if (tab !== "menu") settingsBack.focus();
      else document.querySelector(`[data-settings-subtab="${previous}"]`)?.focus();
    }
  }

  function saveChatPosition() {
    const projectId = state.data?.active_project?.id;
    if (!projectId || state.view !== "chat" || state.restoreChatPosition) return;
    state.chatPositions.set(threadKey(), isChatNearBottom() ? null : els.chatFeed.scrollTop);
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
      target = "chat";
    } else if (view === "compare") {
      target = "missions";
      switchMissionSubtab("compare");
    }
    toggleRoster(false);
    const previous = state.view;
    closeStudioDrawer(target === previous);
    if (target !== "chat") closeMessageMenu();
    if (target !== previous) {
      saveChatPosition();
      state.restoreChatPosition = true;
    }
    if (target === "supervisor" && previous !== target) switchSettingsSubtab("menu");
    state.view = target;
    workbench.navigation(target);
    document.querySelectorAll(".section-quick").forEach(button => {
      if (target === button.dataset.section) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
    document.body.dataset.view = target;
    els.pageHeading.textContent = HEADINGS[target] || ".eter Swarm";
    document.querySelectorAll(".nav-btn").forEach((b) => {
      const selected = b.dataset.view === (target === "focus" ? "squad" : target);
      b.classList.toggle("is-active", selected);
      if (selected) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    document.querySelectorAll(".view-panel").forEach((p) => p.classList.toggle("is-visible", p.id === `view-${target}`));
    renderActivePanel();
    if (target === "missions" && state.missionSubtab === "compare") refreshDiffs();
    if (target === "focus") refreshFocusDiff();
    if (target === "chat") autoResizeChatInput();
    if (target !== previous) {
      const main = document.getElementById("mainContent");
      main.scrollTop = 0;
      (target === "chat" ? main : els.pageHeading).focus({preventScroll: true});
    }
  }

  document.querySelectorAll(".section-quick").forEach(button => {
    button.onclick = () => switchView(button.dataset.section);
  });
  document.getElementById("workspaceChatBtn").addEventListener("click", () => switchView("chat"));
  // The server can switch projects from another window, even during a send.
  function switchProjectDraft(project, thread="main") {
    const previousId = threadKey(), key = threadKey(project, thread);
    if (!previousId || previousId === key) return;
    closeHistory();
    odyssey.close();
    saveChatPosition();
    state.restoreChatPosition = true;
    expandedAnswers.clear();
    olderChat = null;
    state.chatDrafts.set(previousId, {
      text: els.chatInput.value, attachments: state.chatAttachments, chatOnly: chatOnly(),
    });
    const draft = state.chatDrafts.get(key);
    state.chatDrafts.delete(key);
    setMode(project.id==="__chat_general__"||(!state.data.general_chat&&!!draft?.chatOnly));
    els.chatInput.value = draft?.text || "";
    state.chatAttachments = draft?.attachments || [];
    state.diffs = {};
    renderChatImgStrip();
    autoResizeChatInput();
    if(project.id==="__chat_general__")return;
    els.defaultCwdInput.value = project.cwd;
    els.qualityGatesInput.value = (project.quality_gates || []).join(" ; ");
  }

  function updateProgress(event) {
    const events = state.data.orchestration.events ||= [];
    const index = events.findIndex(item => item.agent_id === event.agent_id);
    if (index === -1) events.push(event);
    else events[index] = event;
    renderTelemetry();
    renderMiniRoster();
    if (state.view === "squad" && state.squadSubtab === "units") renderSquad();
    if (state.view === "chat") workbench.progress();
    if (state.view === "focus" && state.focusSlotId === event.agent_id) renderFocus();
    if (state.view === "missions" && state.missionSubtab === "compare") renderCompare();
  }

  function connectWs() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    state.ws = ws;
    ws.onopen = () => {
      if (state.ws === ws) {
        els.statWs.textContent = "Sincronizando";
        els.statWs.classList.remove("is-live");
      }
    };
    ws.onclose = () => {
      if (state.ws !== ws) return;
      connected = false;
      renderFlowControls();
      els.statWs.classList.remove("is-live");
      els.statWs.textContent = "Reconectando";
      setTimeout(() => {
        if (state.ws === ws) connectWs();
      }, 1500);
    };
    ws.onmessage = (ev) => {
      if (state.ws !== ws) return;
      let msg;
      try { msg = JSON.parse(ev.data); } catch (_) { return; }
      if (!msg || typeof msg !== "object") return;
      if (msg.type === "state") {
        if (!msg.state?.active_project?.id || !Array.isArray(msg.state.slots)) return;
        if(!state.data && msg.state.general_chat){
          const pending=msg.state.orchestration?.busy||msg.state.orchestration?.state==="WAITING_APPROVAL";
          let preferred;
          try{preferred=localStorage.getItem("swarm.chatScope");}catch{}
          state.general=!pending && preferred!=="project";
          setMode(state.general);
        }
        const next=state.general&&msg.state.general_chat?msg.state.general_chat:msg.state;
        switchProjectDraft(next.active_project, next.thread_id);
        state.data = msg.state;
        const external = state.data.external_units?.find(unit => unit.provider === "claude");
        if (external && !external.runtime?.auth?.checked) checkClaudeSession();
        connected = true;
        els.statWs.textContent = "En vivo";
        els.statWs.classList.add("is-live");
        renderAll();
      } else if (msg.type === "chat" && state.data) {
        const message = msg.message || msg;
        if (!message || message.project_id !== state.data.active_project?.id || (message.thread_id || "main") !== (state.data.thread_id || "main")) return;
        state.data.chat_messages = state.data.chat_messages || [];
        if (!state.data.chat_messages.some((m) => m.id === message.id)) {
          state.data.chat_messages.push(message);
          if (state.view === "chat") renderChat();
        }
      } else if (msg.type === "slot_update" && msg.slot && state.data) {
        const slot = state.data.slots.find((s) => s.id === msg.slot.slot_id);
        if (slot) {
          slot.runtime = msg.slot;
          renderTelemetry();
          renderMiniRoster();
          if (state.view === "squad" && state.squadSubtab === "units") renderSquad();
          if (state.view === "squad" && state.squadSubtab === "quotas") renderQuotas();
          if (state.view === "missions" && state.missionSubtab === "kanban") renderKanban();
          if (state.view === "chat") renderChat();
          if (state.view === "focus" && state.focusSlotId === msg.slot.slot_id) refreshFocusDiff();
          if (state.view === "missions" && state.missionSubtab === "compare") refreshDiffs();
        }
      } else if (msg.type === "agent_progress" && msg.event && state.data?.orchestration &&
                 msg.project_id === state.data.active_project?.id &&
                 (!msg.thread_id || msg.thread_id === (state.data.thread_id || "main"))) {
        updateProgress(msg.event);
      }
    };
  }

  document.querySelectorAll(".subtab-btn, .mode-btn").forEach(button => {
    button.setAttribute("aria-pressed", String(button.classList.contains("is-active")));
  });
  const rosterToggle = document.getElementById("rosterToggle");
  function toggleRoster(open) {
    rosterToggle.setAttribute("aria-expanded", String(open));
    if (open) checkClaudeSession();
  }
  rosterToggle.addEventListener("click", () => toggleRoster(rosterToggle.getAttribute("aria-expanded") !== "true"));
  document.getElementById("unitRoster").addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.stopPropagation();
      toggleRoster(false);
      rosterToggle.focus();
    }
  });

  const drawerTriggers = document.querySelectorAll("[data-studio-drawer-open]");
  let drawerOpener;
  const drawerClose = document.getElementById("studioDrawerClose");
  const rail = document.getElementById("mainRail");
  const workspace = document.querySelector(".workspace");
  const skipContent = document.querySelector(".skip-content");
  const drawerBackdrop = document.getElementById("studioDrawerBackdrop");
  const mobileStudio = window.matchMedia?.("(max-width: 760px)");

  function closeStudioDrawer(restoreFocus = true) {
    if (drawerBackdrop.hidden) return;
    drawerBackdrop.hidden = true;
    drawerTriggers.forEach(button => button.setAttribute("aria-expanded", "false"));
    rail.removeAttribute("role");
    rail.removeAttribute("aria-modal");
    workspace.inert = false;
    skipContent.inert = false;
    if (restoreFocus) drawerOpener?.focus();
  }

  drawerTriggers.forEach(button => button.addEventListener("click", () => {
    drawerOpener = button;
    drawerBackdrop.hidden = false;
    button.setAttribute("aria-expanded", "true");
    rail.setAttribute("role", "dialog");
    rail.setAttribute("aria-modal", "true");
    drawerClose.focus();
    workspace.inert = true;
    skipContent.inert = true;
  }));
  drawerClose.addEventListener("click", () => closeStudioDrawer());
  drawerBackdrop.addEventListener("click", () => closeStudioDrawer());
  mobileStudio?.addEventListener("change", () => {
    if (!mobileStudio.matches && !drawerBackdrop.hidden) {
      closeStudioDrawer(false);
      (rail.querySelector('.nav-btn[aria-current="page"]') || rosterToggle).focus();
    }
  });
  rail.addEventListener("keydown", event => {
    if (drawerBackdrop.hidden) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeStudioDrawer();
    }
    if (event.key !== "Tab") return;
    const controls = [...rail.querySelectorAll("button:not(:disabled), select:not(:disabled)")]
      .filter(control => control.getClientRects().length);
    const first = controls[0], last = controls.at(-1);
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  // Some mobile browsers resize only their visual viewport when the keyboard opens.
  function fitStudioViewport() {
    const viewport = window.visualViewport;
    const keyboardViewport = viewport.height < window.innerHeight - 80;
    const fit = viewport.scale === 1 && (mobileStudio?.matches || keyboardViewport);
    document.body.toggleAttribute("data-compact-viewport", !!fit && viewport.height <= 440);
    document.body.toggleAttribute("data-fit-viewport", !!fit);
    if (fit) {
      document.body.style.setProperty("--studio-height", `${viewport.height}px`);
      document.body.style.setProperty("--studio-top", `${viewport.offsetTop}px`);
    } else {
      document.body.style.removeProperty("--studio-height");
      document.body.style.removeProperty("--studio-top");
    }
  }
  window.visualViewport?.addEventListener("resize", fitStudioViewport);
  window.visualViewport?.addEventListener("scroll", fitStudioViewport);
  window.addEventListener("resize", () => { if (window.visualViewport) fitStudioViewport(); });
  els.chatInput.addEventListener("focus", () => { if (window.visualViewport) fitStudioViewport(); });
  els.chatInput.addEventListener("blur", () => { if (window.visualViewport) fitStudioViewport(); });
  mobileStudio?.addEventListener("change", () => { if (window.visualViewport) fitStudioViewport(); });
  if (window.visualViewport) fitStudioViewport();

  // Keep the protected panels' markup as authored while exposing control names and selection.
  document.querySelectorAll("#docTabs [data-doc]").forEach(button => {
    button.setAttribute("aria-pressed", String(button.classList.contains("is-selected")));
  });

  // Static listeners
  document.querySelectorAll(".nav-btn").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
  const projectsDisclosure = document.getElementById("projectsDisclosure");
  const projectsList = document.getElementById("studioProjectsList");
  try { projectsDisclosure.setAttribute("aria-expanded", localStorage.getItem("eter-projects-open") === "true" ? "true" : "false"); }
  catch { projectsDisclosure.setAttribute("aria-expanded", "false"); }
  projectsList.hidden = projectsDisclosure.getAttribute("aria-expanded") !== "true";
  projectsDisclosure.addEventListener("click", () => {
    const open = projectsDisclosure.getAttribute("aria-expanded") !== "true";
    projectsDisclosure.setAttribute("aria-expanded", String(open)); projectsList.hidden = !open;
    try { localStorage.setItem("eter-projects-open", String(open)); } catch {}
  });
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
    showToast("Directorio y Quality Gates guardados");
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
  function returnToSquad() {
    switchView("squad");
    els.squadGrid.querySelector(`[data-focus-slot="${state.focusSlotId}"]`)?.focus();
  }

  document.getElementById("focusBackGridBtn").addEventListener("click", returnToSquad);

  async function selectProject(pid) {
    if (els.studioProjects.getAttribute("aria-busy") === "true" || pid === state.data?.active_project?.id) return;
    els.studioProjects.setAttribute("aria-busy", "true");
    try {
      const r = await api(`/api/projects/${encodeURIComponent(pid)}/select`, { method: "POST" });
      // The state broadcast owns the draft and working directories.
      closeStudioDrawer();
      showToast(`Proyecto activo: ${r.active.name}`);
    } catch (err) {
      showToast(err.message);
    } finally {
      els.studioProjects.removeAttribute("aria-busy");
    }
  }

  els.studioProjects.addEventListener("click", event => {
    const button = event.target.closest("[data-project-id]");
    if (!button) return;
    if(state.general){changeScope(false);switchView("chat");}
    if (button.dataset.projectId === state.data?.active_project?.id) closeStudioDrawer();
    else selectProject(button.dataset.projectId);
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
  let npBrowseRequest = 0;

  async function browseProjectDir(path, syncInput = true) {
    const request = ++npBrowseRequest;
    const previousInput = npCwdInput.value;
    try {
      const hidden = npShowHiddenChk && npShowHiddenChk.checked ? "true" : "false";
      const data = await api(`/api/fs/list?path=${encodeURIComponent(path || "")}&show_hidden=${hidden}`);
      if (!newProjectDialog.open || request !== npBrowseRequest) return;
      const focused = document.activeElement;
      const dirFocused = npDirList.contains(focused);
      const shortcut = focused.dataset.npShortcut;
      npParentPath = data.parent || "";
      if (npBrowserPath) npBrowserPath.textContent = data.current;
      if (syncInput && npCwdInput.value === previousInput) npCwdInput.value = data.current;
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
      if (dirFocused) (npDirList.querySelector("button") || npCwdInput).focus();
      if (shortcut) {
        (npShortcuts.querySelector(`[data-np-shortcut="${CSS.escape(shortcut)}"]`) || npCwdInput).focus();
      }
    } catch (err) {
      if (newProjectDialog.open && request === npBrowseRequest) showToast(err.message);
    }
  }

  function openProjectDialog() {
    npNameInput.value = "";
    npCwdInput.value = "";
    npShortcuts.replaceChildren();
    npDirList.replaceChildren();
    npBrowserPath.textContent = "";
    npUpBtn.disabled = true;
    npCreateDirChk.checked = true;
    newProjectDialog.showModal();
    npNameInput.focus();
    browseProjectDir("", true);
  }

  document.getElementById("studioNewProjectBtn").addEventListener("click", openProjectDialog);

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
      closeNpDialog();
      showToast(`Proyecto creado: ${p.name}`);
    } catch (err) {
      showToast(err.message);
    }
  });

  // Keep unsaved edits isolated per project and document across live refreshes.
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
    saveDoc.disabled = true;
    try {
      await api("/api/docs", {method: "POST", body: JSON.stringify({doc_name, content})});
      if (drafts.get(key) === content) drafts.delete(key);
      if (key === fileKey()) {
        (state.data.docs ??= {})[doc_name] = content;
        if (!drafts.has(key)) editingFile = "";
        renderMemory();
      }
      showToast(doc_name + " guardado");
    } catch (err) {
      showToast(err.message);
    } finally {
      saveDoc.disabled = false;
    }
  });

  els.injectContextToggle.addEventListener("change", async () => {
    const pid = state.data?.active_project?.id;
    if (!pid) return;
    await api(`/api/projects/${pid}`, {
      method: "PATCH",
      body: JSON.stringify({ inject_context: els.injectContextToggle.checked }),
    });
    showToast(els.injectContextToggle.checked ? "Memoria habilitada para el líder" : "Inyección de memoria pausada");
  });

  // Each plan carries its own permission. Keep the next plan's default separate.
  try {
    preferredWrite = localStorage.getItem("eterSwarm.chatAllowWrite") !== "false";
    els.chatAllowWriteChk.checked = preferredWrite;
  } catch (_) {
    // Keep the default when storage is unavailable.
  }
  function updateChatWriteLabel() {
    els.chatAllowWriteLabel.textContent = els.chatAllowWriteChk.checked ? "Escritura" : "Solo lectura";
  }
  updateChatWriteLabel();
  els.chatAdminChk.addEventListener("change", renderFlowControls);
  els.chatNetworkChk.addEventListener("change", renderFlowControls);
  els.chatAllowWriteChk.addEventListener("change", () => {
    if (state.data?.orchestration?.state === "WAITING_APPROVAL") {
      renderFlowControls();
      return;
    }
    preferredWrite = els.chatAllowWriteChk.checked;
    renderFlowControls();
    try {
      localStorage.setItem("eterSwarm.chatAllowWrite", String(els.chatAllowWriteChk.checked));
    } catch (_) {
      // The current selection still applies to this session.
    }
  });
  let attachmentSession;
  function studioAttachmentSession() {
    attachmentSession ||= api("/api/chat/attachment-session", {
      method: "POST", headers: { "X-Swarm-Session": "studio" }, signal: AbortSignal.timeout(15000),
    }).then(policy => {
      els.chatFileInput.accept = Object.keys(policy.formats).join(",");
      return policy;
    }).catch(error => {
      attachmentSession = null;
      throw error;
    });
    return attachmentSession;
  }

  function pendingChatSend(projectId) {
    if (!projectId) return null;
    if (!state.pendingChatSends.has(projectId)) {
      let payload = null;
      try {
        payload = JSON.parse(sessionStorage.getItem(`swarm-chat-send:${projectId}`));
      } catch (_) {}
      state.pendingChatSends.set(projectId, payload);
    }
    return state.pendingChatSends.get(projectId);
  }

  function savePendingChatSend(projectId, payload) {
    state.pendingChatSends.set(projectId, payload);
    const key = `swarm-chat-send:${projectId}`;
    try {
      if (payload) sessionStorage.setItem(key, JSON.stringify(payload));
      else sessionStorage.removeItem(key);
    } catch (_) {}
  }

  function renderChatImgStrip() {
    renderFlowControls();
    els.chatImgStrip.hidden = !state.chatAttachments.length;
    els.chatImgStrip.innerHTML = state.chatAttachments.map((entry, index) => {
      const status = entry.status === "ready" ? "Listo" :
        entry.status === "uploading" ? "Cargando…" : entry.error;
      const preview = entry.previewUrl;
      return `<div class="chat-img-chip">
        ${preview ? `<img class="chat-draft-preview" src="${preview}" alt="Vista previa de ${escapeHtml(entry.file.name)}">` : ""}
        <span>${escapeHtml(entry.file.name)} · ${escapeHtml(status)}</span>
        ${entry.status === "error" ? `<button class="btn btn-sm" type="button" data-retry="${index}">Reintentar carga</button>` : ""}
        <button class="btn btn-sm btn-ghost" type="button" data-remove="${index}" aria-label="Quitar ${escapeHtml(entry.file.name)}">×</button>
      </div>`;
    }).join("");
  }

  function attachmentRequest(entry) {
    return `/api/chat/attachments/${entry.key}?project_id=${encodeURIComponent(entry.projectId)}`;
  }

  async function discardChatAttachment(entry) {
    try {
      await api(attachmentRequest(entry), { method: "DELETE" });
    } catch (error) {
      showToast(error.message);
    }
  }

  async function uploadChatAttachment(entry) {
    entry.status = "uploading";
    renderChatImgStrip();
    try {
      await studioAttachmentSession();
      const result = await api(attachmentRequest(entry), {
        method: "PUT",
        signal: AbortSignal.timeout(120000),
        headers: { "X-File-Name": encodeURIComponent(entry.file.name), "Content-Type": "application/octet-stream" },
        body: entry.file,
      });
      if (!/^[a-f0-9]{32}$/.test(result.id || "")) throw new Error("No se confirmó la carga.");
      entry.id = result.id;
      entry.status = "ready";
    } catch (error) {
      if (error.status === 401) attachmentSession = null;
      entry.status = "error";
      entry.error = error.message;
    } finally {
      if (entry.removed) await discardChatAttachment(entry);
      else renderChatImgStrip();
    }
  }

  els.chatImgStrip.addEventListener("click", e => {
    const button = e.target.closest("button");
    if (!button || els.chatImgStrip.inert) return;
    if (button.dataset.retry !== undefined) {
      uploadChatAttachment(state.chatAttachments[Number(button.dataset.retry)]);
      return;
    }
    const [entry] = state.chatAttachments.splice(Number(button.dataset.remove), 1);
    if (entry.previewUrl?.startsWith("blob:")) URL.revokeObjectURL(entry.previewUrl);
    entry.removed = true;
    if (entry.status !== "uploading") discardChatAttachment(entry);
    renderChatImgStrip();
  });

  async function addChatAttachments(files) {
    if (els.chatAttachBtn.disabled) return;
    const projectId = chatData()?.active_project?.id;
    const draft = state.chatAttachments;
    const policy = await studioAttachmentSession();
    if (projectId !== chatData()?.active_project?.id || draft !== state.chatAttachments || els.chatAttachBtn.disabled) return;
    const entries = [];
    for (const file of files) {
      const suffix = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
      if (!Object.hasOwn(policy.formats, suffix) || file.size > policy.max_bytes) {
        showToast(file.size > policy.max_bytes
          ? `${file.name} supera el límite de ${policy.max_bytes / 1048576} MiB.`
          : `Formato no admitido. ${isRaster(file) || file.type.startsWith("image/") ? "Prueba con JPG o PNG." : "Prueba con PDF, Word o TXT."}`);
      } else if (draft.length >= policy.max_files) {
        showToast(`Puedes enviar hasta ${policy.max_files} adjuntos.`);
        break;
      } else {
        const entry = { file, projectId, key: crypto.randomUUID().replaceAll("-", ""), previewUrl: isRaster(file) ? URL.createObjectURL(file) : "" };
        draft.push(entry);
        entries.push(entry);
      }
    }
    await Promise.all(entries.map(uploadChatAttachment));
  }

  function autoResizeChatInput() {
    if (!els.chatInput) return;
    els.chatInput.style.height = "auto";
    els.chatInput.style.height = `${Math.min(180, Math.max(44, els.chatInput.scrollHeight))}px`;
  }

  async function sendStudioChat(buttonApproval = false) {
    if (state.chatSending || (buttonApproval ? els.approvePlan.disabled : els.chatSend.disabled)) return;
    const projectId = chatData()?.active_project?.id;
    if (!projectId) return showToast("Selecciona un proyecto antes de enviar");
    const key = threadKey();
    let payload = pendingChatSend(key);
    const message = buttonApproval ? "Apruebo" : els.chatInput.value.trim();
    const draftFiles = state.chatAttachments.slice();
    if (!payload && !message && !draftFiles.length) return;
    if (!payload) {
      const flow = chatData().orchestration;
      const waiting = flow.state === "WAITING_APPROVAL";
      const approve = waiting && /^(?:apruebo|apruebo el plan|aprobar plan|apruebo esta versión)[.!]*$/iu.test(message);
      if (approve && (flow.busy || !flow.plan || draftFiles.length ||
          els.chatAdminChk.checked !== Boolean(flow.allow_admin) || els.chatAllowWriteChk.checked !== Boolean(flow.allow_write) || els.chatNetworkChk.checked !== Boolean(flow.allow_network))) {
        return showToast("Envía los cambios antes de aprobar.");
      }
      payload = {
        project_id: projectId,
        message: message || "(Archivos adjuntos)",
        action: approve ? "approve" : "message",
        mode: chatOnly() ? "chat" : "agent",
        ...(!waiting&&preference()?{agent_id:preference(),...messageOptions()}:{}),
        thread_id: chatData().thread_id || "main",
        attachment_ids: draftFiles.map(file => file.id),
        send_key: crypto.randomUUID().replaceAll("-", ""),
        allow_write: !chatOnly() && els.chatAllowWriteChk.checked,
        ...(!chatOnly() && els.chatAdminChk.checked ? { allow_admin: true } : {}),
        allow_network: !chatOnly() && els.chatNetworkChk.checked,
        ...(waiting ? { plan_id: flow.plan.plan_id, revision: flow.revision } : {}),
      };
    }
    if (!pendingChatSend(key) && !payload.plan_id && !payload.attachment_ids.length) {
      if (!state.general && /^\/instalar\s+\S+\s+[a-f0-9]{64}(?: con-red)?$/.test(message)) {
        Object.assign(payload,{mode:"agent",allow_write:true,allow_network:message.endsWith(" con-red")});
        delete payload.allow_admin;
      }
      if (/^(?:\/instalar|instala(?:r)?\s+(?:la\s+)?skill)\s+\S+\s+completa[.!]?$/i.test(message) ||
          /^\/(ref(?:erencias)?|captura)(?:\s|$)/i.test(message) ||
          /^(?:busca|mu[eé]strame|m[aá]nda(?:me)?|ens[eé]ñame|dame|quiero ver)\s+(?:\d+\s+)?(?:im[aá]genes|fotos|referencias (?:visuales|de dise[ñn]o))\s/i.test(message)) {
        Object.assign(payload,{mode:"chat",allow_write:false,allow_network:false});
        delete payload.allow_admin;
      }
    }
    state.chatSending = true;
    const edge = els.chatComposerBox.querySelector(".composer-spectrum");
    if (edge) {
      edge.classList.add("is-sending");
      window.setTimeout(() => edge.classList.remove("is-sending"), 1300);
    }
    renderFlowControls();
    try {
      await studioAttachmentSession();
      savePendingChatSend(key, payload);
      const res = await api("/api/chat", {
        method: "POST", body: JSON.stringify(payload), signal: AbortSignal.timeout(30000),
      });
      if (!res.ok) throw new Error(res.error || "No se confirmó el envío");
      savePendingChatSend(key, null);
      const sent = new Set(payload.attachment_ids);
      for (const entry of draftFiles) {
        if (sent.has(entry.id) && entry.previewUrl) URL.revokeObjectURL(entry.previewUrl);
      }
      if (threadKey() === key) {
        if (els.chatInput.value.trim() === payload.message) els.chatInput.value = "";
        state.chatAttachments = state.chatAttachments.filter(file => !sent.has(file.id));
        state.chatPinnedBottom = true;
        renderChatImgStrip();
        autoResizeChatInput();
      } else {
        const draft = state.chatDrafts.get(key);
        if (draft) {
          if (draft.text.trim() === payload.message) draft.text = "";
          draft.attachments = draft.attachments.filter(file => !sent.has(file.id));
        }
      }
      if (payload.action === "approve") showToast("Plan aprobado");
    } catch (err) {
      if (err.status === 401) attachmentSession = null;
      if (err.status >= 400 && err.status < 500) {
        savePendingChatSend(key, null);
        if (err.status === 403 && payload.attachment_ids.length) {
          for (const file of draftFiles) {
            file.status = "error";
            file.error = "Carga no disponible";
          }
          renderChatImgStrip();
        }
      }
      showToast(err.message);
    } finally {
      state.chatSending = false;
      renderFlowControls();
    }
  }
  els.chatSend.addEventListener("click", () => sendStudioChat());
  els.approvePlan.addEventListener("click", () => sendStudioChat(true));
  studioAttachmentSession().catch(() => {});
  els.chatAttachBtn.addEventListener("click", () => els.chatFileInput.click());
  els.chatFileInput.addEventListener("change", () => {
    const files = Array.from(els.chatFileInput.files || []);
    els.chatFileInput.value = "";
    addChatAttachments(files).catch(error => showToast(error.message));
  });
  els.chatInput.addEventListener("paste", e => {
    const files = Array.from(e.clipboardData?.files || []);
    if (!files.length || els.chatAttachBtn.disabled) return;
    e.preventDefault();
    addChatAttachments(files).catch(error => showToast(error.message));
  });
  els.chatComposerBox.addEventListener("dragover", e => e.preventDefault());
  els.chatComposerBox.addEventListener("drop", e => {
    const files = Array.from(e.dataTransfer?.files || []);
    if (!files.length) return;
    e.preventDefault();
    addChatAttachments(files).catch(error => showToast(error.message));
  });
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
    renderFlowControls();
  });
  els.chatInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendStudioChat();
    }
  });
  document.getElementById("clearChatBtn").addEventListener("click", async () => {
    document.getElementById("chatOptions").close();
    if (!window.confirm("¿Archivar este chat y abrir uno nuevo?")) return;
    try {
      await api("/api/chat?" + new URLSearchParams({project_id:chatData().active_project.id,thread_id:chatData().thread_id||"main"}), { method: "DELETE" });
      showToast("Chat archivado");
    } catch (error) { showToast(error.message); }
  });

  function runLearnTopic() {
    const topic = els.learnTopicInput.value.trim();
    if (!topic) return showToast("Escribe el tema que quieres investigar");
    if (els.chatInput.value.trim()) return showToast("Envía o guarda tu borrador primero");
    switchView("chat");
    if(state.general)changeScope(false);
    els.chatInput.value = "Propón un plan para investigar " + topic;
    els.learnTopicInput.value = "";
    els.chatInput.dispatchEvent(new Event("input"));
    els.chatInput.focus();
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
      memorySection("documents");
      docSearch.value = "";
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

  const workbench = window.createWorkbench({state, api, escapeHtml, showToast, switchView, checkClaudeSession,
    buildModelOptions, effortLabel, autoResizeChatInput, scrollChatToBottom, unitStatus, progressText});
  const refreshVisibleClaude = () => {
    if (rosterToggle.getAttribute("aria-expanded") === "true" ||
        state.view === "squad" || (state.view === "focus" && state.focusSlotId === 8) ||
        document.getElementById("quotaSheet")?.open) checkClaudeSession();
  };
  document.addEventListener("visibilitychange", refreshVisibleClaude);
  window.setInterval(refreshVisibleClaude, 60000);
  const odyssey = window.createOdyssey({api,state,showToast,switchView});
  const studioPlus = window.createStudioPlus({state,api,escapeHtml,showToast,studioAttachmentSession,
    switchView,closeStudioDrawer,addChatAttachments,threadKey,sendStudioChat,renderFlowControls,setMode,
    pendingChatSend,chatData,changeScope});
  async function enterMinion(agentId, threadId, title) {
    if (!connected || !state.data?.general_chat) throw new Error("Espera la conexión con Swarm.");
    if (state.chatSending) throw new Error("Espera a que termine el envío.");
    const pid = state.data.general_chat.active_project.id;
    const payload = {project_id:pid, action:threadId ? "switch" : "new", agent_id:agentId};
    if (threadId) payload.thread_id = threadId;
    else payload.title = title || odyssey.defaultChatTitle();
    const result = await api("/api/odyssey/thread", {method:"POST",body:JSON.stringify(payload)});
    // The live snapshot and the HTTP response travel on independent connections.
    for (let n=0; state.data.general_chat.thread_id !== result.active && n<80; n++)
      await new Promise(resolve => setTimeout(resolve, 40));
    if (state.data.general_chat.thread_id !== result.active || state.data.general_chat.agent_id !== agentId)
      throw new Error("Cambió la conversación. Vuelve a abrirla desde Minions.");
    closeHistory();
    changeScope(true);
    switchView("chat");
    if (!mobileStudio.matches) els.chatInput.focus({preventScroll:true});
  }
  const minions = window.createMinions({enterMinion, squadUnits, escapeHtml, api, closeStudioDrawer,
    badge:workbench.badge, showToast, openFocusSlot});
  els.miniRoster.onclick = event => {
    const button = event.target.closest("[data-jump-slot]");
    if (button) openFocusSlot(Number(button.dataset.jumpSlot));
  };
  const newChatButton = document.getElementById("newChatBtn");
  newChatButton.addEventListener("click", () => createConversation(true));
  async function createConversation(general, agentId = null) {
    if (general && agentId) {
      try { await enterMinion(agentId); } catch (err) { showToast(err.message); }
      return;
    }
    if(state.chatSending || newChatButton.disabled)return;
    if(general&&state.data?.general_chat&&!state.general)changeScope(true);
    const projectId = chatData()?.active_project?.id;
    if (!connected || !projectId) return showToast("Espera a que se conecte el Swarm.");
    if (state.chatSending || projectsList.hasAttribute("aria-busy")) return showToast("Espera a que termine la operación.");
    if (newChatButton.disabled) return;
    newChatButton.disabled = true;
    try {
      await api("/api/odyssey/thread", {
        method: "POST", body: JSON.stringify({project_id: projectId, action: "new", title: odyssey.defaultChatTitle()}),
      });
      if (chatData()?.active_project?.id === projectId) {
        switchView("chat");
        if (!mobileStudio?.matches) els.chatInput.focus({preventScroll: true});
      }
    } catch (error) {
      closeStudioDrawer();
      showToast(error.message);
    } finally {
      newChatButton.disabled = false;
    }
  }
  const historyPanel = document.getElementById("conversationHistory");
  const historyToggle = document.getElementById("historyPanelToggle");
  const historyList = document.getElementById("conversationHistoryList");
  let historyRequest = 0;
  function closeHistory() {
    historyRequest++;
    historyPanel.hidden = true;
    historyToggle.setAttribute("aria-expanded", "false");
  }
  async function loadConversations() {
    const projectId = chatData()?.active_project?.id;
    const request = ++historyRequest;
    const sid = ownAgent();
    historyList.textContent = "Cargando conversaciones…";
    if (!projectId) { historyList.textContent = "Conecta un proyecto para ver el historial."; return; }
    try {
      const data = await api(sid ? "/api/minions/"+sid : "/api/odyssey/overview?" + new URLSearchParams({project_id: projectId}));
      if (request !== historyRequest || ownAgent() !== sid || chatData()?.active_project?.id !== projectId) return;
      historyList.replaceChildren();
      const threads = (data.threads || []).filter(t => (t.agent_id || null) === (sid || null)).sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
      if (!threads.length) { historyList.textContent = "Todavía no hay conversaciones."; return; }
      threads.forEach(thread => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "conversation-history-item";
        if (thread.id === data.active) button.setAttribute("aria-current", "true");
        const title = document.createElement("strong");
        title.textContent = thread.title || "Chat sin título";
        const date = document.createElement("span");
        date.textContent = thread.updated_at ? new Date(thread.updated_at * 1000).toLocaleString() : "Sin fecha";
        button.append(title, date);
        button.addEventListener("click", async () => {
          if (thread.id === data.active) { closeHistory(); return; }
          button.disabled = true;
          try {
            if (sid) await enterMinion(sid, thread.id);
            else await api("/api/odyssey/thread", {method: "POST", body: JSON.stringify({project_id: projectId, action: "switch", thread_id: thread.id})});
            closeHistory();
          } catch (error) { showToast(error.message); button.disabled = false; }
        });
        historyList.append(button);
      });
    } catch (error) {
      if (request !== historyRequest) return;
      historyList.textContent = "No se pudo recuperar el historial. ";
      const retry = document.createElement("button"); retry.type = "button"; retry.className = "btn btn-sm"; retry.textContent = "Reintentar";
      retry.addEventListener("click", loadConversations); historyList.append(retry);
    }
  }
  function openHistory() { historyPanel.hidden = false; historyToggle.setAttribute("aria-expanded", "true"); loadConversations(); }
  historyToggle.addEventListener("click", () => historyPanel.hidden ? openHistory() : closeHistory());
  document.getElementById("historyClose").addEventListener("click", closeHistory);
  document.getElementById("historyNew").addEventListener("click", () => { closeHistory(); createConversation(!!state.general, ownAgent()); });
  document.getElementById("chatHistoryBtn").addEventListener("click", () => { switchView("chat"); openHistory(); });
  document.querySelectorAll("[data-odyssey]").forEach(button => {
    button.onclick = () => {
      closeStudioDrawer(false);
      odyssey.open(button.dataset.odyssey);
    };
  });
  document.getElementById("openOdyssey").onclick = () => {
    document.getElementById("chatOptions").close();
    odyssey.open();
  };
  // Open Chat by default while preserving explicit view links.
  (() => {
    const qp = new URLSearchParams(location.search).get("view");
    const valid = new Set(["chat", "squad", "quotas", "missions", "docs", "supervisor"]);
    const initial = valid.has(qp) ? qp : "chat";
    switchView(initial);
  })();

  connectWs();
})();
