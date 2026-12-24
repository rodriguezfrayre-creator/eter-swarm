"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const key = $("key");
  const notice = $("notice");
  const base = "/api/chat/admin/";
  const WAIT_MS = 30000;
  const request = (action, options) => fetch(base + action, {...options, signal:AbortSignal.timeout(WAIT_MS)});
  const expired = "Sin solicitud vigente para esta sesión. Vuelve al chat en el navegador donde aprobaste el plan.";
  const headers = {"X-Swarm-Admin": "1"};
  let timer, deadline, operation, rsaKey;
  function close(message) {
    clearInterval(timer);
    key.value = "";
    key.disabled = true;
    $("operation").hidden = true;
    $("time").textContent = "";
    notice.textContent = message;
  }
  function tick() {
    const seconds = Math.ceil((deadline - Date.now()) / 1000);
    if (seconds <= 0) return close("La solicitud caducó. Revisa el plan en el chat.");
    $("time").textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }
  async function start() {
    if (window.top !== window || !window.isSecureContext || !crypto.subtle) {
      return close("Abre el enlace HTTPS del Swarm en tu navegador.");
    }
    const resp = await request("challenge", {method:"POST", headers, cache:"no-store", redirect:"error"});
    if (!resp.ok) return close(resp.status === 401 ? "Inicia sesión de nuevo en el Swarm." : expired);
    operation = await resp.json();
    const der = Uint8Array.from(atob(operation.key), c => c.charCodeAt(0));
    rsaKey = await crypto.subtle.importKey("spki", der, {name:"RSA-OAEP", hash:"SHA-256"}, false, ["encrypt"]);
    deadline = Date.now() + operation.seconds * 1000;
    notice.textContent = "Tarea " + operation.task + ". Revisa la orden que Linux ejecutará como administrador.";
    const program = operation.program;
    if (program) {
      notice.textContent = "Tarea " + operation.task + " · Plan " + program.plan + " · Versión " + program.revision;
      $("worker").textContent = program.worker;
      $("scope").textContent = (program.network ? "Con red" : "Red privada") + " · Carpeta / · " +
        (program.executable !== operation.argv[0] ? "Destino " + program.executable + " · " : "") +
        "Un argumento por línea";
      $("details").hidden = false;
      $("decline").hidden = false;
      $("command").textContent = operation.argv.map((arg, i) =>
        (i === 0 ? "Programa  " : "Arg. " + i + "  ") + JSON.stringify(arg)).join("\n");
    } else {
      $("command").textContent = operation.argv.join(" ");
    }
    $("operation").hidden = false;
    key.disabled = false;
    timer = setInterval(tick, 1000);
    tick();
  }
  async function submit() {
    if (key.disabled || !key.value) return;
    if (Date.now() >= deadline) return close(expired);
    const plain = new TextEncoder().encode(key.value + "\n");
    key.value = "";
    if (plain.length > 318 || plain.includes(0)) {
      plain.fill(0);
      notice.textContent = "La clave no es válida para esta operación.";
      return;
    }
    close("Enviando autorización…");
    try {
      const label = Uint8Array.from(operation.token.match(/../g), h => parseInt(h, 16));
      const encrypted = await crypto.subtle.encrypt({name:"RSA-OAEP", label}, rsaKey, plain);
      plain.fill(0);
      const response = await request("confirm", {
        method:"POST", cache:"no-store", redirect:"error", body:encrypted,
        headers:{...headers, "Content-Type":"application/octet-stream", "X-Swarm-Ticket":operation.token,
          ...(operation.program ? {"X-Swarm-Program":operation.program.digest} : {})}
      });
      if (response.status === 202) {
        close("Solicitud enviada. Linux comprobará la clave. Consulta el resultado en el chat.");
        location.replace("/");
      } else if (response.status === 429) close("Espera un minuto antes de intentarlo de nuevo.");
      else close(response.status >= 500 ? "Resultado desconocido. Comprueba el chat antes de repetir." : expired);
    } catch {
      close("Resultado desconocido al autorizar. Comprueba el chat antes de repetir.");
    } finally {
      plain.fill(0);
    }
  }
  $("decline").addEventListener("click", async () => {
    if (!operation?.program || key.disabled) return;
    close("Rechazando la orden…");
    try {
      const response = await request("decline", {
        method:"POST", cache:"no-store", redirect:"error", headers:{...headers,"X-Swarm-Ticket":operation.token}
      });
      if (response.status === 204) location.replace("/");
      else close(response.status >= 500 ? "Resultado desconocido. Comprueba el chat antes de repetir." : expired);
    } catch {
      close("Resultado desconocido al rechazar. Comprueba el chat antes de repetir.");
    }
  });
  $("confirm").addEventListener("click", submit);
  key.addEventListener("keydown", event => { if (event.key === "Enter") submit(); });
  window.addEventListener("pagehide", () => close(expired));
  window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
  start().catch(() => close("No se pudo abrir la autorización. Vuelve al chat y revisa tu sesión."));
})();
