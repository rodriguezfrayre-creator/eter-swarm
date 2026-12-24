"use strict";
// Reuse the active project's state and the Leader's existing permissions.
window.createWorkbench = function ({
  state,
  api,
  escapeHtml: esc,
  showToast,
  switchView,
  buildModelOptions,
  effortLabel,
  autoResizeChatInput,
  scrollChatToBottom,
  unitStatus,
  progressText,
  checkClaudeSession,
}) {
  const $ = (id) => document.getElementById(id);
  const glyph = (name) =>
    `<svg aria-hidden="true" class="icon" viewBox="0 0 24 24"><use href="#wi-${name}"/></svg>`;
  const badge = (s) =>
    `<span aria-hidden="true" class="agent-badge tint-${Number(s.id) % 8}">${esc(
      s.name
        .trim()
        .split(/\s+/)
        .slice(0, 2)
        .map((w) => w[0])
        .join("")
        .toUpperCase(),
    )}</span>`;
  const slots = () => state.data?.slots || [];
  const flow = () => state.data?.orchestration || {};
  const project = () => state.data?.active_project?.id;
  const leader = () => slots().find((s) => s.id === flow().leader_id) || slots()[0];
  const modelName = (s) =>
    s?.model
      ? (s.available_models || []).find((m) => m.slug === s.model)?.display_name || s.model
      : "Automático";
  const taskLabels = {
    pending: "Pendiente",
    working: "En curso",
    blocked: "Bloqueada",
    error: "Error",
    done: "Lista",
  };
  const lanes = [
    ["pending", "Pendiente"],
    ["working", "En curso"],
    ["blocked", "Bloqueada"],
    ["done", "Lista"],
  ];
  const laneOf = (t) => (t.status === "error" ? "blocked" : t.status);
  const tabs = [$("quickChat"), $("showPlanBtn"), $("showProgressBtn")];
  $("quickChat").onclick = () => switchView("chat");
  function navigation(view) {
    const active = ["chat", "missions", "squad"].indexOf(view === "focus" ? "squad" : view);
    tabs.forEach((b, i) =>
      i === active ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"),
    );
    document.querySelectorAll(".work-sheet[open]").forEach((sheet) => sheet.close());
  }

  function welcome() {
    const shortcuts = state.general ? [
      ["find","Buscar en la web","/web "],
      ["steps","Explicar","Explícame "],
      ["image","Buscar imágenes","/referencias "],
      ["list","Comparar","Compara "],
    ] : [
      ["steps", "Planificar", "Prepara un plan para "],
      ["changes", "Revisar cambios", "Revisa los cambios del proyecto y "],
      ["check", "Probar código", "Comprueba el proyecto y "],
      ["list", "Buscar un error", "Investiga este error: "],
    ];
    return `<div class="chat-empty-state">
      <h3 class="chat-empty-title">${state.general ? "¿Qué quieres saber?" : `¿En qué trabajamos<span> en ${esc(state.data.active_project.name)}?</span>`}</h3>
      <div class="quick-ideas">${shortcuts
        .map(
          ([icon, label, text]) =>
            `<button type="button" data-idea="${esc(text)}">${glyph(icon)}${label}</button>`,
        )
        .join("")}</div>
    </div>`;
  }
  $("chatFeed").addEventListener("click", (event) => {
    const idea = event.target.closest("[data-idea]");
    if (!idea || $("chatInput").readOnly) return;
    const input = $("chatInput");
    if (!input.value.trim()) input.value = idea.dataset.idea;
    input.focus();
    input.dispatchEvent(new Event("input", { bubbles: true }));
    autoResizeChatInput();
  });

  let chosenId,
    originalModel;
  function chooseAgent(id) {
    const slot = slots().find((s) => s.id === id);
    if (!slot) return;
    chosenId = id;
    originalModel = slot.model || "";
    $("agentPicker")
      .querySelectorAll("button")
      .forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.pick) === id)));
    const select = $("chosenModel");
    select.innerHTML = buildModelOptions(slot);
    if (originalModel && ![...select.options].some((o) => o.value === originalModel)) {
      select.add(new Option(originalModel, originalModel));
    }
    select.value = originalModel;
    $("modelNote").textContent =
      "Este cambio afecta a " + slot.name + " en todos los proyectos. Se usará en sus próximos turnos.";
    updatePicker();
  }
  function updatePicker() {
    const s = slots().find((s) => s.id === chosenId);
    const locked =
      !s || flow().busy || flow().state === "WAITING_APPROVAL" || unitStatus(s) === "running";
    $("applyModel").disabled = locked || $("chosenModel").value === originalModel;
    $("chosenModel").disabled = locked;
    api.sync();
    $("pickerWarning").textContent =
      locked ? "Espera a que termine la misión para cambiar el modelo." : "";
  }
  $("chosenModel").onchange = updatePicker;
  $("agentPicker").onclick = (e) => {
    const b = e.target.closest("[data-pick]");
    if (b) chooseAgent(Number(b.dataset.pick));
  };
  $("applyModel").onclick = async () => {
    const s = slots().find((s) => s.id === chosenId);
    if (!s) return;
    if ((s.model || "") !== originalModel) {
      chooseAgent(s.id);
      return showToast("El modelo cambió en otra sesión. Revisa la selección.");
    }
    updatePicker();
    if ($("applyModel").disabled) return;
    const model = $("chosenModel").value;
    try {
      await api("/api/slots/" + s.id, {method:"PATCH", key:["model",String(s.id)], body:JSON.stringify({model})},
        () => chosenId === s.id && "#applyModel");
      if (chosenId === s.id && $("chosenModel").value === model) $("modelSheet").close();
      showToast("Modelo guardado para " + s.name);
    } catch (err) {
      if (chosenId === s.id) $("modelNote").textContent = err.message;
    } finally {
      updatePicker();
    }
  };
  function quotaRows() {
    const reset = (t) =>
      t && Number.isFinite(Number(t))
        ? new Date(Number(t) * 1000).toLocaleString("es-MX", {
            day: "numeric",
            month: "short",
            hour: "2-digit",
            minute: "2-digit",
          })
        : "";
    return [...slots(), ...(state.data?.external_units || [])]
      .map((s) => {
        const q = s.quota || {};
        const windows = [
          ["5 horas", q.primary_free, q.primary_resets_at],
          ["7 días", q.secondary_free, q.secondary_resets_at],
          ["30 días", q.monthly_free],
        ].filter(([, n]) => n != null && Number.isFinite(Number(n)));
        return `<section class="usage-item">
        <h3>${badge(s)}${esc(s.name)}<small>${s.provider === "opencode" ? "Estimación" : s.reserved ? "Reserva" : ""}</small></h3>
        ${
          q.unlimited
            ? "Local · sin límite"
            : !q.available || !windows.length
              ? "Sin datos verificados"
              : windows
                  .map(
                    ([label, n, t]) =>
                      `<div><span>${label}</span><small>${t ? "Reinicio " + esc(reset(t)) : ""}</small><b class="${n < 30 ? "low" : ""}">${Number(n).toLocaleString("es-MX", { maximumFractionDigits: 1 })}%</b></div>`,
                  )
                  .join("")
        }
      </section>`;
      })
      .join("");
  }
  let reportVersion = 0;
  let reportProject;
  async function showResults() {
    const target = $("agentResults"), pid = project(), version = ++reportVersion;
    reportProject = pid;
    target.textContent = "Consultando resultados…";
    if (!pid) { target.textContent = "Elige un proyecto."; return; }
    try {
      const data = await api("/api/usage/phases?project_id=" + encodeURIComponent(pid), {}, "#taskPerformance > summary");
      if (version !== reportVersion || pid !== project()) return;
      const rows = data.performance || [];
      target.replaceChildren();
      if (!rows.length) target.textContent = "Aquí verás los resultados de las próximas misiones.";
      for (const item of rows) {
        const box = document.createElement("section");
        const name = slots().find(s => s.id === item.agent)?.name || ("Unidad " + item.agent);
        const title = document.createElement("strong");
        title.textContent = name + " · " + item.kind;
        box.append(title);
        const line = text => {
          const p = document.createElement("p");
          p.textContent = text;
          box.append(p);
        };
        line(item.model + " · " + (item.mean_ms / 1000).toFixed(1) + " s de media");
        line(item.first_pass + " a la primera · " + item.repaired + " con corrección · " + item.failed + " fallidas o revertidas · " + item.unverified + " sin verificar");
        line(item.tested + " con pruebas de proyecto · " + (item.tokens == null ? "sin datos de tokens" :
          Number(item.tokens).toLocaleString("es-MX") + " tokens en " + item.measured + "/" + item.attempts + " tareas · " + item.over_budget + " sobre el presupuesto"));
        target.append(box);
      }
    } catch {
      if (version === reportVersion) target.textContent = "No se pudo consultar el rendimiento.";
    }
  }
  $("taskPerformance").ontoggle = () => { if ($("taskPerformance").open) showResults(); };
  function sheet(id) {
    const dialog = $(id);
    if (!dialog || !state.data) return;
    document.querySelectorAll(".work-sheet[open]").forEach((el) => el.close());
    if (id === "modelSheet") {
      $("agentPicker").innerHTML = slots()
        .map(
          (s) => `<button type="button" data-pick="${s.id}">${badge(s)}<span>${esc(s.name)}</span></button>`,
        )
        .join("");
      if (leader()) chooseAgent(leader().id);
    }
    if (id === "quotaSheet") {
      checkClaudeSession?.(true);
      $("quotaList").innerHTML = quotaRows();
      if ($("taskPerformance").open) showResults();
    }
    dialog.showModal();
    dialog.scrollTop = 0;
    if (id === "modelSheet")
      $("agentPicker").querySelector("[aria-pressed=true]")?.scrollIntoView({ block: "nearest" });
  }
  document.querySelectorAll("[data-panel]").forEach((b) => {
    b.setAttribute("aria-haspopup", "dialog");
    b.setAttribute("aria-controls", b.dataset.panel);
    b.onclick = () => sheet(b.dataset.panel);
  });
  document.querySelectorAll(".work-sheet").forEach((dialog) => {
    dialog.addEventListener("click", (e) => {
      const r = dialog.getBoundingClientRect();
      if (
        (e.target === dialog &&
          (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) ||
        e.target.closest("[data-dismiss]")
      )
        dialog.close();
      const button = e.target.closest("[data-destination]");
      if (!button) return;
      dialog.close();
      const dest = button.dataset.destination;
      if (dest === "changes") toggleDiff();
      else switchView(dest);
    });
  });
  function controls() {
    const label = $("chatAdminChk").checked ? "Admin" : $("chatAllowWriteChk").checked
      ? $("chatNetworkChk").checked
        ? "Escritura y red"
        : "Escritura"
      : "Solo lectura";
    $("composerPermissions").querySelector("span").textContent = label;
    $("composerPermissions").setAttribute("aria-label", "Permisos del plan · " + label);
    if (state.data && !state.data.general_chat) {
      $("composerModel").querySelector("span").textContent = modelName(leader());
      $("composerModel").setAttribute("aria-label", "Configurar modelos · " + modelName(leader()));
    }
    if ($("modelSheet").open) updatePicker();
    if ($("quotaSheet").open) {
      $("quotaList").innerHTML = quotaRows();
      if ($("taskPerformance").open && reportProject !== project()) showResults();
    }
  }

  // Keep disclosures open through WebSocket updates. Only public progress is rendered.
  const timeline = document.createElement("details");
  timeline.id = "liveSteps";
  timeline.addEventListener("toggle", (event) => {
    const panel = event.target;
    if (!panel.open || !panel.isConnected || !panel.getClientRects().length) return;
    const bounds = panel.getBoundingClientRect();
    const feed = $("chatFeed").getBoundingClientRect();
    if (bounds.bottom > feed.bottom && bounds.top >= feed.top)
      panel.scrollIntoView({ block: bounds.height > feed.height ? "start" : "nearest" });
  }, true);
  const changes = document.createElement("section");
  changes.id = "chatChanges";
  changes.hidden = true;
  let currentPlan,
    currentProject,
    lastSteps = "",
    diffRequest;
  function resetDiff() {
    diffRequest?.abort();
    diffRequest = null;
    changes.hidden = true;
    changes.replaceChildren();
    $("inlineChanges").setAttribute("aria-expanded", "false");
  }
  function progress() {
    if (state.general) {timeline.hidden=true;resetDiff();lastSteps="";return;}
    const o = flow(),
      tasks = o.plan?.tasks || [],
      events = o.events || [];
    const key = [project(), o.mission_id || o.plan?.plan_id, o.revision].join("/");
    if (key !== currentPlan) {
      lastSteps = "";
      currentPlan = key;
      timeline.open = false;
      resetDiff();
    }
    timeline.hidden = !tasks.length && (!events.length || o.state === "IDLE");
    if (timeline.hidden) return;
    const label = tasks.length
      ? `${tasks.filter((t) => t.status === "done").length} de ${tasks.length} ${tasks.length === 1 ? "tarea" : "tareas"}${tasks.some((t) => ["error", "blocked"].includes(t.status)) ? " · Revisar" : ""}`
      : o.state === "DEBATING"
        ? "Revisión del plan"
        : "Preparando el plan";
    const next = JSON.stringify([
      label,
      events,
      o.task_issues, o.strategy, o.inventory, o.performance, o.routing, o.verified, o.can_rollback, o.rolled_back, o.completed_steps, o.applied,
      tasks.map((t) => [t.task_id, t.status, t.instruction, t.dependencies, t.role]),
    ]);
    if (next === lastSteps) return;
    lastSteps = next;
    const expanded = new Set([...timeline.querySelectorAll("details[open]")].map((d) => d.dataset.step));
    const heading = document.createElement("summary");
    heading.innerHTML = glyph("steps") + "Pasos · " + esc(label) + glyph("down");
    if (!timeline.firstElementChild) timeline.append(heading);
    else timeline.firstElementChild.innerHTML = heading.innerHTML;
    const rows = document.createElement("div");
    rows.className = "step-list";
    const note = (line) => {
      const p = document.createElement("p");
      p.textContent = line;
      rows.appendChild(p);
    };
    if (o.strategy) note("Modo " + o.strategy);
    if (o.inventory) note("Copia · " + o.inventory.files + " archivos · " + (o.inventory.bytes/1048576).toFixed(1) + " MiB · " + o.inventory.omitted + " omitidos");
    if (o.design?.palette?.length) note("Paleta de referencia · " + o.design.palette.join(" "));
    if (o.completed_steps?.length) note("Pasos recuperados · " + o.completed_steps.join(", "));
    if (o.verified) {
      if (o.verified.visual?.length) o.verified.visual.forEach(note);
      if (o.verified.uncovered?.length) note("Sin analizador específico · " + o.verified.uncovered.join(", "));
      note((!o.verified.ok ? "Revisión pendiente" : o.verified.level === "sin verificar" ? "Sin verificar" :
        o.verified.level === "parcial" ? "Verificación parcial" : "Comprobaciones superadas") +
        (o.verified.checked?.length ? " · " + o.verified.checked.join(", ") : ""));
      if (!o.verified.ok) (o.verified.issues || []).slice(0,3).forEach(note);
    }
    if (o.rolled_back) note("Respaldo restaurado");
    else if (o.can_rollback) note("Respaldo disponible · Menú del chat → Revertir última misión");
    for (const e of events.filter((e) => e.role !== "Worker")) {
      const actor = slots().find((s) => s.id === e.agent_id);
      const line = document.createElement("p");
      line.textContent = [actor?.name || e.role, e.log_snippet].filter(Boolean).join(" · ");
      rows.appendChild(line);
    }
    tasks.forEach((t, i) => {
      const step = document.createElement("details");
      step.dataset.step = t.task_id;
      step.open = expanded.has(t.task_id);
      const h = document.createElement("summary");
      h.innerHTML = `<i class="task-dot lane-${laneOf(t)}"></i><span>${esc(t.task_id)} · ${esc(t.role.split(" · ").slice(0, 2).join(" · "))}</span><small>${taskLabels[t.status] || "Pendiente"}</small>${glyph("down")}`;
      const text = document.createElement("p");
      text.textContent =
        t.instruction + (t.dependencies.length ? "\nDepende de " + t.dependencies.join(", ") : "");
      step.append(h, text);
      const timing = o.performance?.[t.task_id];
      if (timing) {
        const detail = document.createElement("p");
        detail.textContent = timing.kind + " · " + (timing.ms / 1000).toFixed(1) + " s · presupuesto orientativo de " + timing.budget.toLocaleString() + " tokens";
        step.append(detail);
      }
      const route = o.routing?.[t.task_id];
      if (route?.model) {
        const metadata = document.createElement("p");
        const agent = slots().find(s=>s.id===route.agent_id);
        metadata.textContent = [agent?.name,route.model,route.effort && effortLabel(route.effort),route.reason].filter(Boolean).join(" · ");
        step.append(metadata);
      }
      const issue = o.task_issues?.[t.task_id];
      if (typeof issue === "string") {
        const detail = document.createElement("p");
        detail.textContent = issue;
        step.append(detail);
      }
      rows.appendChild(step);
    });
    timeline.querySelector(".step-list")?.remove();
    timeline.appendChild(rows);
  }
  function mount() {
    const feed = $("chatFeed");
    if (currentProject !== project()) {
      currentProject = project();
      resetDiff();
      document.querySelectorAll(".work-sheet[open]").forEach((d) => d.close());
    }
    progress();
    if (timeline.parentNode !== feed) feed.append(timeline, changes);
  }
  function toggleDiff() {
    if (!changes.hidden) {
      resetDiff();
      return;
    }
    mount();
    changes.hidden = false;
    $("inlineChanges").setAttribute("aria-expanded", "true");
    changes.innerHTML = `<header><strong>${glyph("changes")} Cambios del proyecto</strong><button type="button" data-refresh>Actualizar</button><button type="button" aria-label="Cerrar cambios" data-close>${glyph("cross")}</button></header><div class="patch-body"></div>`;
    changes.querySelector("[data-close]").onclick = () => {
      resetDiff();
      $("inlineChanges").focus();
    };
    changes.querySelector("[data-refresh]").onclick = loadDiff;
    loadDiff();
    scrollChatToBottom(true);
  }
  $("inlineChanges").onclick = toggleDiff;

  // The API exposes a repository diff, not a per-message audit log.
  async function loadDiff() {
    const area = changes.querySelector(".patch-body");
    if (api.busy(["inline", project()])) return;
    const controller = (diffRequest = new AbortController());
    const slot = slots().find((s) => !s.runtime?.worktree_path || s.runtime.project_id !== project());
    if (!slot) {
      area.textContent = "Consulta los cambios por unidad en Misiones → Comparador.";
      return;
    }
    area.textContent = "Leyendo cambios de Git…";
    try {
      const data = await api("/api/slots/" + slot.id + "/diff", {signal:controller.signal, key:["inline",project()], quiet:true}, () => changes.querySelector("[data-refresh]"));
      if (controller !== diffRequest) return;
      if (data.worktree) {
        area.textContent = "Consulta este entorno en el comparador de Misiones.";
        return;
      }
      const diff = data.diff || "";
      if (!diff.startsWith("diff --git ")) {
        area.textContent = diff.slice(0, 350) || "No hay diferencias disponibles en Git.";
        return;
      }
      const patches = diff.split(/^(?=diff --git )/m);
      area.replaceChildren();
      const count = document.createElement("p");
      count.textContent = `${patches.length} ${patches.length === 1 ? "archivo" : "archivos"} · Incluye cambios anteriores del proyecto`;
      area.append(count);
      let next = 0;
      const more = document.createElement("button");
      more.type = "button";
      more.textContent = "Mostrar más archivos";
      function batch() {
        more.remove();
        const end = Math.min(next + 30, patches.length);
        for (; next < end; next++) {
          const patch = patches[next],
            file = document.createElement("details");
          const path = data.changed_files?.[next] || patch.split("\n", 1)[0].replace(/^.* b\//, "");
          const summary = document.createElement("summary");
          summary.innerHTML = glyph("down") + "<span>" + esc(path) + "</span>";
          file.append(summary);
          file.ontoggle = () => {
            if (!file.open || file.childElementCount > 1) return;
            const bin = /^GIT binary patch$/m.test(patch);
            const view = document.createElement("pre");
            const lines = patch.slice(0, 150000).split("\n");
            const start = lines.findIndex((l) => l.startsWith("@@"));
            view.innerHTML = bin
              ? "Archivo binario"
              : lines
                  .slice(Math.max(1, start), Math.max(1, start) + 380)
                  .map(
                    (line) =>
                      `<span class="${line.startsWith("+") ? "plus" : line.startsWith("-") ? "minus" : line.startsWith("@@") ? "hunk" : ""}">${esc(line.slice(0, 1600))}</span>`,
                  )
                  .join("\n");
            if (!bin && (lines.length > 380 || patch.length > 150000 || lines.some((l) => l.length > 1600)))
              view.append("\nVista previa parcial");
            file.append(view);
            if (file.getBoundingClientRect().bottom > $("chatFeed").getBoundingClientRect().bottom)
              file.scrollIntoView({ block: "nearest" });
          };
          area.append(file);
        }
        if (next < patches.length) area.append(more);
      }
      more.onclick = batch;
      batch();
      if (state.chatPinnedBottom) scrollChatToBottom(true);
    } catch (e) {
      if (!controller.signal.aborted) area.textContent = "No se pudieron leer los cambios. " + e.message;
    }
  }

  let boardId = "",
    filter = "",
    selected = "",
    boardRender = "";
  function board(plan) {
    const identity = JSON.stringify([project(), plan?.plan_id, flow().revision]);
    const tasks = plan?.tasks || [];
    if (boardId !== identity) {
      boardId = identity;
      filter = "";
      selected = "";
    }
    const hash = JSON.stringify([
      identity,
      filter,
      selected,
      tasks.map((t) => [t.task_id, t.role, t.instruction, t.dependencies, t.status]),
    ]);
    if (hash === boardRender) return;
    boardRender = hash;
    const picker = $("lanePicker"),
      root = $("kanbanBoard"),
      peek = $("taskPeek");
    const active = document.activeElement;
    const previous = active?.dataset.lane ?? active?.dataset.card;
    const buttons = [["", "Todas"], ...lanes];
    const number = (key) => tasks.filter((t) => !key || laneOf(t) === key).length;
    $("laneSelect").replaceChildren(
      ...buttons.map(([k, label]) => new Option(label + " · " + number(k), k, false, k === filter)),
    );
    picker.innerHTML = buttons
      .map(
        ([k, label]) =>
          `<button type="button" data-lane="${k}" aria-pressed="${k === filter}">${label} <small>${number(k)}</small></button>`,
      )
      .join("");
    root.classList.toggle("one-lane", Boolean(filter));
    // Keep original task indices for keyboard return, selection and details.
    const order = ["error", "blocked", "working", "pending", "done"];
    root.innerHTML = tasks.map((task, index) => ({task, index}))
      .filter(({task}) => !filter || laneOf(task) === filter)
      .sort((a,b) => order.indexOf(a.task.status) - order.indexOf(b.task.status))
      .map(({task:t, index:i}) => `<button type="button" class="kanban-card lane-${esc(laneOf(t))}" data-card="${i}"
        aria-expanded="${t.task_id === selected}" aria-controls="taskPeek">
        <small><i class="task-dot"></i>${esc(taskLabels[t.status] || "Pendiente")}</small>
        <span>${esc(t.instruction)}</span><b>${esc(t.role.split(" · ").slice(0, 2).join(" · "))} · ${esc(t.task_id)}</b>
      </button>`).join("") || '<p class="quiet-meta">' +
        (filter ? "Sin tareas en este estado." : "Todavía no hay tareas en este plan.") + '</p>';
    const t = tasks.find((t) => t.task_id === selected);
    peek.hidden = !t;
    if (t) {
      peek.innerHTML = `<header><b>${esc(t.task_id)}</b><button type="button" aria-label="Cerrar detalle">${glyph("cross")}</button></header>
        <div><small>${esc(taskLabels[t.status])} · ${esc(t.role)}</small><p>${esc(t.instruction)}</p>
        ${t.dependencies.length ? "Depende de " + esc(t.dependencies.join(", ")) : "Sin dependencias"}</div>`;
      peek.querySelector("button").onclick = () => closeTask(t);
    }
    if (previous !== undefined)
      document
        .querySelector(
          active.hasAttribute("data-lane") ? `[data-lane="${previous}"]` : `[data-card="${previous}"]`,
        )
        ?.focus({ preventScroll: true });
  }
  function closeTask(t) {
    selected = "";
    const plan = flow().plan;
    board(plan);
    const i = plan?.tasks.findIndex((task) => task.task_id === t.task_id);
    document.querySelector(`[data-card="${i}"]`)?.focus();
  }
  $("laneSelect").onchange = (e) => {
    filter = e.target.value;
    selected = "";
    board(flow().plan);
  };
  $("lanePicker").onclick = (e) => {
    const btn = e.target.closest("[data-lane]");
    if (!btn) return;
    filter = btn.dataset.lane;
    selected = "";
    board(flow().plan);
  };
  $("kanbanBoard").onclick = (e) => {
    const btn = e.target.closest("[data-card]");
    if (!btn) return;
    const t = flow().plan?.tasks[Number(btn.dataset.card)];
    if (!t) return;
    if (selected === t.task_id) {
      closeTask(t);
      return;
    }
    selected = t.task_id;
    board(flow().plan);
    $("taskPeek").querySelector("button")?.focus();
    $("taskPeek").scrollIntoView({ block: "nearest" });
  };
  $("taskPeek").onkeydown = (e) => {
    if (e.key === "Escape") $("taskPeek").querySelector("button")?.click();
  };
  const refreshQuotas = () => { $("quotaList").innerHTML = quotaRows(); };
  return { badge, controls, mount, navigation, welcome, board, progress, refreshQuotas };
};
