"use strict";
window.bindMissionActions = function ({api, chatData, state, session, render, notice}) {
  const $ = id => document.getElementById(id);
  const request = () => {
    const data = chatData(), flow = data?.orchestration;
    return {project_id:data?.active_project?.id, thread_id:data?.thread_id || "main",
      plan_id:flow?.plan?.plan_id, revision:flow?.revision};
  };
  const same = mission => JSON.stringify(request()) === JSON.stringify(mission);
  async function change(action, button) {
    const flow = chatData()?.orchestration, mission = request();
    if (state.general || flow?.busy || !flow?.["can_" + action] || button.disabled) return;
    if (action === "rollback" && !window.confirm("¿Restaurar el respaldo de " + (flow.applied || "los") +
      " archivos de la última misión? Si hay cambios posteriores se detendrá la reversión.")) return;
    try {
      await api("/api/orchestration/" + action, {
        method:"POST", body:JSON.stringify(mission), key:[action, mission],
        prepare:async () => {
          await session();
          if (!same(mission)) throw new Error("La misión cambió. Revisa el plan antes de continuar.");
        },
      }, () => same(mission) && "#" + button.id);
      const current = request();
      if (current.project_id === mission.project_id && current.thread_id === mission.thread_id &&
          current.plan_id === mission.plan_id) $("chatOptions").close();
      notice(action === "resume" ? "Revisa la nueva versión antes de aprobar" : "Respaldo restaurado");
    } finally { render(); }
  }

  // Delegation also covers a replacement of the toolbar or options menu.
  document.addEventListener("click", event => {
    const b = event.target.closest("#stopAllBtn,#resumeMission,#rollbackMission,#cancelPlanBtn");
    if (!b || b.disabled) return;
    api.perform(async () => {
      if (b.id === "stopAllBtn") {
        const units = state.data?.slots.map(slot => slot.id) || [];
        const result = await api("/api/stop-all", {method:"POST"}, "#stopAllBtn");
        const reported = new Set(result.results.map(row => row.slot_id));
        if (reported.size !== result.results.length || units.some(id => !reported.has(id)))
          return notice("No se pudo confirmar la detención de todas las unidades. Revisa el equipo antes de repetir.");
        notice("Detención confirmada por el servidor");
      } else if (b.id === "cancelPlanBtn") {
        const mission = request(), project_id = mission.project_id;
        try {
          const r = await api("/api/orchestration/cancel", {
            method:"POST", body:JSON.stringify({project_id}), key:["cancel", project_id],
          }, () => request().project_id === project_id && "#cancelPlanBtn");
          notice(r.cancelled ? "Plan cancelado" : "Ya no hay un plan en curso");
        } finally { render(); }
      } else await change(b.id === "resumeMission" ? "resume" : "rollback", b);
    });
  });
};
