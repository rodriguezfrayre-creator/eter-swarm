"use strict";
// The endpoints use several different acknowledgement formats. Never display raw error bodies.
window.swarmHttp = (() => {
  const labels = {
    "stop-all":"detener las unidades", resume:"reanudar la misión", rollback:"revertir la última misión",
    cancel:"cancelar el plan", refresh:"verificar las cuentas", settings:"guardar los ajustes",
    branding:"guardar la identidad", claude:"guardar la identidad", custom:"guardar el tema",
    "gemini-key":"guardar el puente Gemini", state:"consultar los ajustes", list:"listar las carpetas",
    projects:"crear el proyecto", select:"cambiar de proyecto", docs:"guardar el documento",
    login:"iniciar sesión", verify:"verificar la cuenta", connection:"guardar la cuenta",
    agents:"agregar el agente", diff:"leer los cambios", apply:"aplicar el parche",
    cleanup:"limpiar el entorno", start:"iniciar la vista previa", stop:"detener la vista previa",
    "quality-gates":"ejecutar las comprobaciones", upload:"subir el documento",
    phases:"consultar el consumo", knowledge:"guardar conocimiento", "pin-decision":"fijar la decisión",
    "attachment-session":"preparar la sesión", chat:"enviar el mensaje", content:"leer la respuesta",
    status:"consultar Claude", thread:"gestionar el chat", overview:"consultar el historial",
    skills:"gestionar la guía", item:"guardar la entrada", remove:"borrar la entrada",
    schedule:"programar la tarea", unschedule:"quitar la tarea", capture:"guardar la captura",
    research:"investigar", "delete-image":"borrar la captura", routines:"programar la rutina",
    change:"cambiar la rutina", plan:"preparar la revisión SSH", execute:"ejecutar la orden SSH",
  };
  function title(path, method) {
    if (path === "/api/chat" && method === "DELETE") return "archivar el chat";
    if (path === "/api/remote") return method === "GET" ? "consultar equipos" : "registrar el equipo";
    if (method === "DELETE") return "eliminar el elemento";
    if (path.startsWith("/api/chat/attachments/")) return "cargar el adjunto";
    return labels[path.split("/").pop()] || ({
      projects:"actualizar el proyecto", slots:"actualizar la unidad", agents:"guardar la identidad",
      minions:"consultar el minion", chat:"consultar los modelos",
    })[path.split("/")[2]] || "completar la solicitud";
  }

  function confirmed(path, method, data, body) {
    if (!data || typeof data !== "object" || Array.isArray(data) || data.ok === false) return false;
    if (method === "GET") {
      if (path.endsWith("/diff")) return typeof data.diff === "string" && !data.diff.startsWith("Error leyendo diff:");
      if (path === "/api/remote") return Array.isArray(data.hosts);
      if (path === "/api/fs/list") return Array.isArray(data.dirs) && typeof data.current === "string";
      if (path.endsWith("/content")) return typeof data.content === "string";
      if (path.endsWith("/thread")) return Array.isArray(data.messages);
      if (path.endsWith("/overview") || path.startsWith("/api/minions/")) return Array.isArray(data.threads);
      if (path.endsWith("/skills")) return Array.isArray(data.installed);
      if (path.endsWith("/status")) return typeof data.connected === "boolean";
      if (path.startsWith("/api/chat/models/")) return Array.isArray(data.models);
      return Object.keys(data).length > 0;
    }
    if (path === "/api/chat/attachment-session") return !!data.formats;
    if (path === "/api/chat/claude/login") return data.pending === true || data.connected === true;
    if (path === "/api/chat/studio/skills") {
      if (body.action === "file") return typeof data.text === "string";
      if (["package","preview"].includes(body.action)) return !!data.digest && !!data.source;
    }
    if (method === "PUT") return /^[a-f0-9]{32}$/.test(data.id);
    if (path === "/api/projects" || path === "/api/remote") return !!data.id;
    if (path.startsWith("/api/projects/") && method === "PATCH")
      return data.id === decodeURIComponent(path.split("/")[3]) && data.inject_context === body.inject_context;
    if (path.endsWith("/select")) return data.ok === true && data.active?.id === decodeURIComponent(path.split("/")[3]);
    if (path.endsWith("/verify")) return typeof data.connected === "boolean";
    if (path.includes("/preview/"))
      return data.slot_id === Number(path.split("/")[3]) && data.running === path.endsWith("/start");
    if (path === "/api/minions/routines") return !!data.id && !!data.thread_id;
    if (path.endsWith("/plan")) return !!data.token && data.host?.id === path.split("/")[3];
    if (path.endsWith("/execute")) return Array.isArray(data.results) || "exit_code" in data;
    if (data.ok !== true) return false;
    if (path === "/api/stop-all")
      return Array.isArray(data.results) && data.results.length > 0 &&
        data.results.every(row => Number.isInteger(row?.slot_id) && ["idle","stopped","done","error"].includes(row.status) &&
          row.ok !== false);
    if (path.endsWith("/cancel")) return typeof data.cancelled === "boolean";
    if (path.endsWith("/thread")) return !!data.active && (body.action !== "switch" || body.thread_id === data.active);
    if (path.endsWith("/custom")) return !!data.custom_theme;
    if (path.endsWith("/gemini-key")) return typeof data.configured === "boolean" && !!data.model;
    if (path.endsWith("/upload")) return !!data.doc;
    if (path === "/api/branding") return !!data.branding;
    if (path === "/api/chat" && method === "DELETE") return !!data.active;
    if (path === "/api/odyssey/capture" || path === "/api/odyssey/research") return !!data.id;
    if (path === "/api/agents" || path.endsWith("/connection")) return !!data.slot;
    return true;
  }

  function problem(action, status) {
    const hint = status === 409 ? "Comprueba el estado actual antes de repetir."
      : [401,403].includes(status) ? "Revisa la sesión y los permisos."
      : [400,413,422].includes(status) ? "Revisa los datos y vuelve a intentarlo."
      : "Comprueba el estado y vuelve a intentarlo.";
    return Object.assign(new Error(`No se pudo ${action} (HTTP ${status}). ${hint}`), {status});
  }

  async function request(path, init, action, blob) {
    let response;
    try { response = await fetch(path, {headers:{"Content-Type":"application/json"}, ...init}); }
    catch {
      throw new Error(`Fallo de red al ${action}. Comprueba la conexión y el estado antes de repetir.`);
    }
    if (!response.ok) throw problem(action, response.status);
    try {
      if (blob) return await response.blob();
      const data = await response.json();
      const route = path.split("?")[0];
      const needsBody = route.endsWith("/thread") || route.endsWith("/skills") || route.startsWith("/api/projects/");
      const body = needsBody && typeof init.body === "string" ? JSON.parse(init.body) : {};
      if (confirmed(route, init.method, data, body)) return data;
    } catch { /* No JSON or malformed response: the outcome cannot be inferred. */ }
    if (path.endsWith("/quality-gates")) throw new Error("Falló la verificación. Revisa los resultados de la unidad.");
    throw new Error(`No se pudo confirmar el resultado al ${action}. Comprueba el estado antes de repetir.`);
  }
  return {title, request};
})();
