"use strict";
// HTTP is authoritative. A live update can replace controls, but cannot acknowledge an HTTP request.
window.createServerActions = function ({notice, connected}) {
  const WAIT_MS = 30000, LONG_WAIT_MS = 120000;
  const locks = window.createActionControls();
  const active = new Set();
  const unknown = action => `Resultado desconocido al ${action}. Comprueba el estado antes de repetir.`;
  const offline = action => new Error(`Sin conexión para ${action}. Espera a que Swarm vuelva a estar en vivo.`);

  function track({key, control, action, timeout, quiet}, start) {
    const release = key ? locks.acquire(key, control) : () => {};
    return new Promise((resolve, reject) => {
      const controller = new AbortController();
      const job = {sent:false, lost:false, finish, controller, action};
      const timer = setTimeout(() => finish(new Error(unknown(action))), timeout);
      active.add(job);
      function finish(error, value) {
        if (!active.delete(job)) return;
        clearTimeout(timer);
        job.cleanup?.();
        release();
        if (error) {
          controller.abort();
          if (!quiet && !job.lost) notice(error.message);
          reject(error);
        } else resolve(value);
      }
      const settle = (err, data) => { if (!job.lost) finish(err, data); };
      start(job).then(data => settle(null, data), settle);
    });
  }

  async function api(path, options = {}, control = null) {
    const {method = "GET", label, key, prepare, blob, quiet, signal, ...init} = options;
    const route = path.split("?")[0];
    const action = label || window.swarmHttp.title(route, method);
    const write = method !== "GET" && route !== "/api/chat/attachment-session";
    const timeout = /\/(execute|research|capture|quality-gates|upload|skills)$/.test(route) || method === "PUT"
      ? LONG_WAIT_MS : WAIT_MS;
    const identity = key || ((control || route.endsWith("/login")) && [method, path]);
    return track({key:identity, control, action, timeout, quiet:quiet ?? !identity}, async job => {
      const abort = job.controller.signal;
      if (signal) {
        const cancel = () => job.finish(new Error(unknown(action)));
        if (signal.aborted) return cancel();
        signal.addEventListener("abort", cancel, {once:true});
        job.cleanup = () => signal.removeEventListener("abort", cancel);
      }
      if (write && !connected()) throw offline(action);
      if (prepare) await prepare();
      if (abort.aborted) return;
      if (write && !connected()) throw offline(action);
      job.sent = write;
      return window.swarmHttp.request(path, {...init, method, signal:abort}, action, blob);
    });
  }

  function interrupt(job) {
    if (!job.sent || job.lost) return;
    job.lost = true;
    job.controller.abort();
    notice(unknown(job.action));
  }
  function disconnected() {
    for (const job of active) interrupt(job);
  }
  function synchronized() {
    for (const job of active) if (job.lost) job.finish(new Error(unknown(job.action)));
    locks.sync();
  }

  // /ws currently streams snapshots only. This adapter is opt-in for commands with
  // an explicit, versioned observation. No event inferred from a generic snapshot.
  async function send(socket, {action, target, control, label, payload, before, expected}) {
    const id = JSON.stringify([action, target]);
    const validId = part => (typeof part === "string" && part.trim().length > 0) || Number.isSafeInteger(part);
    const destination = Array.isArray(target) ? target : [target];
    const confirmable = Number.isSafeInteger(before?.version) && before.value != null && before.value !== expected &&
      expected != null && destination.length > 0 && destination.every(validId) && action && before.action === action &&
      JSON.stringify(before.target) === JSON.stringify(target);
    const version = before?.version;
    return track({key:["socket",id], control, action:label, timeout:WAIT_MS}, async job => {
      if (socket?.readyState !== 1 || !connected()) throw offline(label);
      try { socket.send(payload); } catch { throw offline(label); }
      job.sent = true;
      const lost = () => interrupt(job);
      socket.addEventListener?.("close", lost, {once:true});
      job.cleanup = () => socket.removeEventListener?.("close", lost);
      if (!confirmable) notice("Solicitud enviada");
      return new Promise((resolve, reject) => {
        if (!confirmable) return;
        job.observe = event => {
          if (JSON.stringify([event?.action, event?.target]) !== id ||
              !Number.isSafeInteger(event.version) || event.version <= version) return;
          if (event.error === true) reject(new Error(`No se pudo ${label}. Revisa el estado y vuelve a intentarlo.`));
          else if (event.value === expected && !event.error) resolve(event);
        };
      });
    });
  }
  function observe(event) {
    for (const job of active) if (!job.lost) job.observe?.(event);
  }

  // Event handlers with no local recovery still consume the rejection.
  async function perform(work) {
    try { await work(); }
    catch (err) { notice(err.message); }
  }
  const handle = fn => event => perform(() => fn(event));
  const byData = (name, value) => () => Array.from(document.querySelectorAll("[data-" + name + "]"))
    .find(el => el.getAttribute("data-" + name) === String(value));
  return Object.assign(api, {handle, byData, guard:locks.guard, sync:locks.sync, busy:locks.busy, perform,
    disconnected, synchronized, send, observe, WAIT_MS});
};
