"use strict";
// Display-only contrast: derives the --ui-* tokens and never touches the user's theme values.
window.readableColors = (() => {
  const TEXT = 4.5, EDGE = 3, WHITE = [255,255,255], BLACK = [0,0,0];
  const FIELDS = ["surface","field","control","hover","ink","muted","border","focus","accent","accent-ink","accent-border",
    "accent-hover","accent-hover-ink","status","status-ink","status-border","status-error"];

  // Computed colors only: rgb(), rgba() or color(srgb …). Anything else keeps the CSS defaults.
  function parse(css) {
    const match = /^(rgba?\(|color\(srgb )([^)]+)\)$/.exec(css || "");
    if (!match) return null;
    const [r,g,b,alpha = 1] = match[2].split(/[\s,/]+/).filter(Boolean).map(Number);
    const scale = match[1].startsWith("color") ? 255 : 1;
    const color = [r,g,b].map(v => Math.min(255, Math.max(0, v * scale)));
    return [...color, alpha].some(Number.isNaN) ? null : [...color, alpha];
  }
  const mix = (from, to, amount) => [0,1,2].map(i => Math.round(from[i] + (to[i] - from[i]) * amount));
  const flatten = (color, base) => mix(base, color, color[3] ?? 1);
  const css = color => "#" + color.map(v => v.toString(16).padStart(2, "0")).join("");
  function luminance(color) {
    const [r,g,b] = color.map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4);
    return .2126 * r + .7152 * g + .0722 * b;
  }
  function ratio(a, b) {
    const [high,low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (high + .05) / (low + .05);
  }
  const worst = (color, grounds) => Math.min(...grounds.map(ground => ratio(color, ground)));
  const pole = grounds => worst(WHITE, grounds) > worst(BLACK, grounds) ? WHITE : BLACK;

  // Keeps the hue when possible and moves towards black or white only as far as needed.
  function legible(color, grounds, minimum) {
    const target = pole(grounds);
    for (let step = 0; step <= 20; step++) {
      const candidate = mix(color, target, step / 20);
      if (worst(candidate, grounds) >= minimum) return candidate;
    }
    return target;
  }

  function derive(source, custom = {}) {
    const canvas = flatten(source.canvas, WHITE);
    const token = {surface:custom.bgCanvas ? canvas : flatten(source.surface, canvas)};
    const {surface} = token, away = pole([surface]) === WHITE ? BLACK : WHITE;
    // On a chosen background, inner surfaces move away from the ink so contrast can only grow.
    [["field",.12],["control",.06],["hover",.2]].forEach(([key,amount]) => {
      token[key] = custom.bgCanvas ? mix(surface, away, amount) : flatten(source[key], surface);
    });
    const grounds = [surface, token.field, token.control, token.hover];
    const on = (key, base, minimum) => legible(flatten(source[key], base), grounds, minimum);
    token.ink = on("ink", surface, TEXT);
    token.muted = on("muted", surface, TEXT);
    token.border = on("border", surface, EDGE);
    token.accent = flatten(custom.accent ? source.userAccent : source.accent, surface);
    token["accent-hover"] = flatten(custom.accent2 ? source.userAccent2 : custom.accent ? source.userAccent : source["accent-hover"], surface);
    token["accent-ink"] = legible(flatten(source["accent-ink"], surface), [token.accent], TEXT);
    token["accent-hover-ink"] = legible(flatten(source["accent-hover-ink"], surface), [token["accent-hover"]], TEXT);
    token["accent-border"] = legible(token.accent, grounds, EDGE);
    token.focus = legible(custom.accent ? token.accent : flatten(source.focus, surface), grounds, EDGE);
    token.status = flatten(source.status, canvas);
    token["status-ink"] = legible(flatten(source["status-ink"], token.status), [token.status], TEXT);
    token["status-error"] = legible(flatten(source["status-error"], token.status), [token.status], TEXT);
    token["status-border"] = legible(custom.accent ? token.accent : flatten(source["status-border"], canvas), [canvas], EDGE);
    return token;
  }

  function apply(root, custom = {}) {
    FIELDS.forEach(key => root.style.removeProperty("--ui-" + key));
    root.style.removeProperty("--ui-scheme");
    const probe = document.createElement("i");
    document.body.append(probe);
    const read = name => {
      // color-mix resolves every CSS color syntax to sRGB numbers.
      probe.style.color = `color-mix(in srgb, var(${name}) 100%, transparent)`;
      return parse(getComputedStyle(probe).color);
    };
    const source = {}, names = {canvas:"--bg-canvas", userAccent:"--accent", userAccent2:"--accent-2"};
    FIELDS.forEach(key => { names[key] = "--ui-" + key; });
    const ready = Object.entries(names).every(([key,name]) => source[key] = read(name));
    probe.remove();
    if (!ready) return;
    const tokens = derive(source, custom);
    for (const [key,color] of Object.entries(tokens)) root.style.setProperty("--ui-" + key, css(color));
    root.style.setProperty("--ui-scheme", pole([tokens.surface]) === WHITE ? "dark" : "light");
  }
  return {parse, ratio, legible, derive, apply};
})();
