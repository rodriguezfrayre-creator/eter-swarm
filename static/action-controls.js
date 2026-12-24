"use strict";
// Resolve controls again after live renders. The registry owns the lock, never the node.
window.createActionControls = function () {
  const pending = new Map(), painted = new Map();
  const observer = new MutationObserver(sync);

  function resolve(control) {
    if (typeof control === "function") return resolve(control());
    if (!control) return [];
    if (typeof control === "string") return document.querySelectorAll(control);
    if (control.id) return [document.getElementById(control.id)].filter(Boolean);
    return [control];
  }

  function sync() {
    const active = new Set();
    for (const job of pending.values()) {
      for (const el of resolve(job.control)) active.add(el);
    }
    for (const [el, prior] of painted) {
      if (active.has(el)) continue;
      painted.delete(el);
      if (!prior.disabled) el.disabled = false;
      if (prior.busy === null) el.removeAttribute("aria-busy");
      else el.setAttribute("aria-busy", prior.busy);
      el.removeAttribute("data-action-busy");
    }
    for (const el of active) {
      if (!painted.has(el)) {
        // Cloning a pending element also clones its temporary accessibility attributes.
        const clone = el.hasAttribute("data-action-busy");
        painted.set(el, {disabled: !clone && el.disabled, busy: clone ? null : el.getAttribute("aria-busy")});
        el.setAttribute("aria-busy", "true");
        el.setAttribute("data-action-busy", "");
      }
      if (!el.disabled) el.disabled = true;
    }
  }

  function acquire(key, control) {
    const id = JSON.stringify(key);
    if (pending.has(id)) throw new Error("Esta acción sigue en curso. Espera el resultado.");
    const job = {control};
    pending.set(id, job);
    if (pending.size === 1)
      observer.observe(document.body, {subtree:true, childList:true, attributes:true, attributeFilter:["disabled"]});
    sync();
    return () => {
      if (pending.get(id) !== job) return;
      pending.delete(id);
      if (!pending.size) observer.disconnect();
      sync();
    };
  }

  async function guard(key, control, work) {
    const release = acquire(key, control);
    try { return await work(); }
    finally { release(); }
  }
  return {acquire, guard, sync, busy: key => pending.has(JSON.stringify(key))};
};
