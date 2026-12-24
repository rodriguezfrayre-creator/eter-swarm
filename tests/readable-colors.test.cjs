"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const sandbox = {};
new Function("window", fs.readFileSync(path.join(__dirname, "../static/readable-colors.js"), "utf8"))(sandbox);
const {parse, ratio, legible, derive} = sandbox.readableColors;

test("ratio matches the WCAG reference values", () => {
  assert.equal(ratio([0,0,0], [255,255,255]), 21);
  assert.equal(ratio([119,119,119], [255,255,255]).toFixed(2), "4.48");
});

test("parse accepts computed colors and rejects unresolved ones", () => {
  assert.deepEqual(parse("rgb(1, 2, 3)"), [1,2,3,1]);
  assert.deepEqual(parse("color(srgb 1 0 0.2 / 0.5)"), [255,0,51,.5]);
  assert.equal(parse("var(--x)"), null);
  assert.equal(parse(""), null);
});

test("a readable color stays as chosen", () => {
  assert.deepEqual(legible([84,36,79], [[255,247,242]], 4.5), [84,36,79]);
});

test("every pair is readable for any background and accent", () => {
  const steps = [0,60,119,128,200,255], colors = [];
  for (const r of steps) for (const g of steps) for (const b of steps) colors.push([r,g,b,1]);
  for (const bg of colors) for (const accent of [bg, [128,128,128,1], [255,0,0,1], [0,0,0,.2]]) {
    const source = Object.fromEntries(["surface","field","control","hover","ink","muted","border","focus","accent","accent-ink",
      "accent-border","accent-hover","accent-hover-ink","status","status-ink","status-border","status-error"].map(key => [key, bg]));
    Object.assign(source, {canvas:bg, userAccent:accent, userAccent2:accent});
    const before = structuredClone(source), custom = Object.freeze({bgCanvas:"x", accent:"x", accent2:"x"});
    const t = derive(source, custom), where = JSON.stringify({bg,accent});
    assert.deepEqual(source, before);
    for (const ground of [t.surface, t.field, t.control, t.hover]) {
      assert.ok(ratio(t.ink, ground) >= 4.5 && ratio(t.muted, ground) >= 4.5, where);
      assert.ok(ratio(t.border, ground) >= 3 && ratio(t.focus, ground) >= 3 && ratio(t["accent-border"], ground) >= 3, where);
    }
    assert.ok(ratio(t["accent-ink"], t.accent) >= 4.5 && ratio(t["accent-hover-ink"], t["accent-hover"]) >= 4.5, where);
    assert.ok(ratio(t["status-ink"], t.status) >= 4.5 && ratio(t["status-error"], t.status) >= 4.5, where);
  }
});
