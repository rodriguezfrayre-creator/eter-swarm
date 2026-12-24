// Run from repository root with the worker environment or node tools/check_workbench.cjs [screenshots].
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict");
const tools = path.join(require("node:os").homedir(), ".local/share/eter-swarm-tools");
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(tools, "browsers");
const { chromium } = require(require.resolve("playwright", { paths: [tools, __dirname] }));
const host = "https://studio.test",
  out = process.argv[2];
const slots = [
  "Bangboo Ops",
  "Stelle QA",
  "Silver Core",
  "OpenCode Go",
  "Hoshimi UI",
  "Fairy Local",
  "Astra Prime",
].map((name, i) => ({
  id: i + 1,
  name,
  code: "UNIT-0" + (i + 1),
  provider: i === 3 ? "opencode" : i === 5 ? "ollama" : "codex",
  role: [
    "Coordinación",
    "Control de calidad",
    "Desarrollo",
    "Multimodelo",
    "Interfaz",
    "Memoria",
    "Arquitectura",
  ][i],
  model: i === 0 ? "model-1" : "",
  reserved: i === 6,
  effort: "medium",
  sandbox: "workspace-write",
  recommended: {},
  available_models: [
    { slug: "model-1", display_name: "Modelo estándar" },
    { slug: "model-2", display_name: "Modelo rápido" },
  ],
  quota: {
    available: true,
    unlimited: i === 5,
    primary_free: [86, 92, 68, 99, 76, 100, 8][i],
    secondary_free: 80,
    monthly_free: i === 3 ? 93 : undefined,
  },
  runtime: { auth: { logged_in: true }, status: "idle" },
}));
const projects = [
  ".eter Swarm",
  "Odysseus",
  "Fairy",
  "Recetas",
  "Estudio",
  "Biblioteca",
  "Archivo",
  "Apuntes",
  "Taller",
  "Proyectos",
].map((name, i) => ({ id: "test" + i, name, cwd: "/demo/" + i }));
function fixture(status = "IDLE") {
  const tasks = [
    "Adaptar el menú para móviles.",
    "Revisar los permisos del plan.",
    "Probar la navegación con teclado.",
    "Comprobar los botones a 320 px.",
  ].map((instruction, i) => ({
    instruction,
    task_id: "T" + (i + 1),
    status: status === "WAITING_APPROVAL" ? "pending" : ["done", "working", "pending", "blocked"][i],
    dependencies: i ? ["T1"] : [],
    role: slots[2 + (i % 2)].name,
    output: null,
  }));
  return {
    slots,
    projects,
    active_project: projects[0],
    config: { theme: "sekai-eter", branding: {} },
    chat_messages:
      status === "IDLE"
        ? []
        : [
            "Mejora el menú para que pueda usarlo con una mano.",
            "Voy a colocar Chat, Misiones y Agentes abajo y agrupar las opciones en el menú superior.",
            "¿Cómo va la revisión?",
            "Silver Core terminó la navegación. OpenCode está revisando los permisos del plan.",
          ].map((content, i) => ({
            id: "m" + i,
            content,
            role: i % 2 ? "leader" : "user",
            cognitive_mode: "HITL",
            project_id: projects[0].id,
            created_at: 1797503000 + i * 60,
          })),
    orchestration: {
      state: status,
      allow_write: true,
      allow_network: true,
      revision: 1,
      leader_id: 1,
      critic_id: 2,
      busy: status === "EXECUTING",
      plan:
        status === "IDLE"
          ? null
          : { plan_id: "plan", objective: "Revisar la navegación en móvil y escritorio.", tasks },
      events:
        status === "EXECUTING"
          ? [
              {
                agent_id: 4,
                role: "Worker",
                state: "working",
                current_task: "T2",
                log_snippet: "En ejecución",
              },
            ]
          : [],
    },
  };
}
async function test(b, width, height) {
  const mobile = width <= 760;
  const p = await b.newPage({
    viewport: { width, height },
    hasTouch: mobile,
    isMobile: mobile,
    serviceWorkers: "block",
  });
  const errors = [],
    writes = [];
  p.setDefaultTimeout(3500);
  p.on("pageerror", (e) => errors.push(e.message));
  await p.addInitScript(() => {
    window.WebSocket = class {
      constructor() {
        window.emitDemo = (s) => this.onmessage({ data: JSON.stringify({ type: "state", state: s }) });
      }
      close() {}
    };
  });
  await p.route("**/*", async (route) => {
    const req = route.request(),
      u = new URL(req.url()),
      name = u.pathname;
    if (u.origin === host) {
      if (req.method() === "GET" && (name === "/" || name.startsWith("/static/"))) {
        const file = path.resolve(name === "/" ? "static/index.html" : "." + name);
        if (file.startsWith(path.resolve("static") + "/") && fs.existsSync(file))
          return route.fulfill({ path: file });
      }
      if (name === "/api/usage/phases") return route.fulfill({json:{groups:[],performance:[{
        agent:1,kind:"visual",model:"<modelo>",mean_ms:2200,attempts:5,first_pass:3,repaired:1,failed:1,unverified:0,tested:4,measured:4,tokens:4500,over_budget:1
      }]}});
      if (name === "/api/chat/attachment-session")
        return route.fulfill({ json: { formats: {".png": "image/png"}, max_bytes: 10240, max_files: 8 } });
      if (name.startsWith("/api/chat/attachments/") && ["PUT","DELETE"].includes(req.method()))
        return route.fulfill({ json: {id: "b".repeat(32)} });
      if (
        (req.method() === "PATCH" && name === "/api/slots/3") ||
        (req.method() === "POST" && name === "/api/chat")
      ) {
        writes.push([name, req.postDataJSON()]);
        return route.fulfill({ json: { ok: true } });
      }
      if (name.endsWith("/diff"))
        return route.fulfill({
          json: {
            files: 1,
            changed_files: ["static/app.js"],
            diff: "diff --git a/static/app.js b/static/app.js\n--- a/static/app.js\n+++ b/static/app.js\n@@ -1 +1 @@\n-const view = 'squad';\n+const view = 'chat';",
          },
        });
    }
    errors.push(req.method() + " " + u.pathname);
    return route.abort();
  });
  const emit = async (data) => {
    await p.evaluate((s) => window.emitDemo(s), data);
    await p.waitForTimeout(110);
  };
  const snap = async (name) => {
    await p.evaluate(() => {
      document.activeElement.blur();
      return document.fonts.ready;
    });
    const sizes = await p.evaluate(() => [
      innerWidth,
      document.documentElement.scrollWidth,
      innerHeight,
      document.documentElement.scrollHeight,
    ]);
    assert(sizes[1] <= sizes[0] + 1 && sizes[3] <= sizes[2] + 1, name + " " + sizes);
    if (out) await p.waitForTimeout(250);
    if (out) await p.screenshot({ path: path.join(out, name + "-" + width + ".png") });
  };
  await p.goto(host + "/");
  await emit(fixture());
  await snap("inicio");
  // A focus-induced layout shift used to swallow the first tap on small screens.
  await p.click("#chatMode");
  assert(await p.isEnabled("#chatAttachBtn"));
  const [picker] = await Promise.all([p.waitForEvent("filechooser"), p.click("#chatAttachBtn")]);
  await picker.setFiles({
    name: "test.png", mimeType: "image/png",
    buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=", "base64"),
  });
  await p.waitForSelector("#chatSendBtn:enabled");
  await p.locator(".chat-draft-preview").evaluate(img => img.decode());
  await p.click("#chatMode");
  assert.equal(await p.textContent("#chatMode"), "Agente");
  await p.click("#chatImgStrip [data-remove]");
  await p.waitForSelector("#chatImgStrip", {state: "hidden"});
  await p.evaluate(() => document.querySelector("#toast").classList.remove("is-open"));
  await p.click("[data-idea]");
  assert((await p.inputValue("#chatInput")).startsWith("Prepara"));
  await p.fill("#chatInput", "");
  await p.locator("#chatInput").blur();
  await p.click("#composerModel");
  await p.click("[data-pick='3']");
  await p.selectOption("#chosenModel", "model-2");
  await snap("modelos");
  await p.click("#applyModel");
  await p.waitForSelector("#modelSheet", { state: "hidden" });
  assert.deepEqual(writes.shift(), ["/api/slots/3", { model: "model-2" }]);
  await p.evaluate(() => document.querySelector("#toast").classList.remove("is-open"));
  await p.click(".chat-toolbar [data-panel=quotaSheet]");
  await p.click("#taskPerformance summary");
  await p.waitForSelector("#agentResults section");
  assert((await p.innerText("#agentResults")).includes("3 a la primera"));
  assert.equal(await p.locator("#agentResults modelo").count(),0);
  await snap("cuotas");
  assert.equal(await p.locator(".usage-item").count(), 7);
  await p.keyboard.press("Escape");
  await emit(fixture("EXECUTING"));
  await snap("chat");
  await p.click("#liveSteps > summary");
  await p.click("#liveSteps details summary");
  await snap("pasos");
  await p.click(".chat-toolbar [data-panel=chatOptions]");
  await snap("menu");
  await p.click("[data-destination=changes]");
  await p.click("#chatChanges details summary");
  await p.waitForSelector("#chatChanges .plus");
  assert((await p.isVisible("#chatChanges .plus")) && (await p.isVisible("#chatChanges .minus")));
  await snap("cambios");
  await p.click("[data-close]");
  await p.click("#showPlanBtn");
  await snap("tablero");
  assert.match(await p.innerText("#missionPriority"), /25%/);
  assert.equal(await p.locator("#kanbanBoard [data-card]").first().getAttribute("data-card"), "3");
  assert.match(await p.innerText("#missionPriority"), /1 tarea bloqueada/);
  await p.click("[data-card='1']");
  assert(await p.isVisible("#taskPeek"));
  await p.keyboard.press("Escape");
  assert(!(await p.isVisible("#taskPeek")));
  if (mobile) await p.selectOption("#laneSelect", "working");
  else await p.click("[data-lane='working']");
  assert.equal(await p.locator("[data-card]").count(), 1);
  await p.click("#workspaceChatBtn");
  await p.click("#showProgressBtn");
  await snap("agentes");
  assert(!(await p.isVisible("#unitAlert")), "Reserved agents do not raise quota alerts");
  const fresh = structuredClone(fixture("EXECUTING"));
  fresh.slots[6].reserved = false;
  await emit(fresh);
  assert.equal(await p.getAttribute("#unitAlert", "data-unit"), "7");
  assert.equal(await p.locator("#squadGrid .unit-row").first().getAttribute("data-focus-slot"), "7");
  fresh.slots[6].quota.primary_free = 92;
  await emit(fresh);
  assert(!(await p.isVisible("#unitAlert")));
  await p.click(mobile ? ".section-quick[data-section=docs]" : ".nav-btn[data-view=docs]");
  await p.fill("#docSearch", "decisiones");
  await p.click('[data-doc="DECISIONS.md"]');
  await p.click("#toggleDocEditor");
  await p.fill("#docEditor", "Borrador de prueba");
  await emit(fresh);
  assert.equal(await p.inputValue("#docEditor"), "Borrador de prueba");
  assert.equal(await p.inputValue("#docSearch"), "decisiones");
  await p.click(mobile ? ".section-quick[data-section=supervisor]" : ".nav-btn[data-view=supervisor]");
  await p.click("[data-settings-subtab=mobile]");
  assert(await p.isVisible("#accessDescription"));
  assert(!(await p.isVisible("#settingsApproval")));
  await p.click("#settingsBack");
  assert(await p.isVisible("#settingsMenu"));
  assert.equal(await p.locator("#squadGrid .slot-card").count(), 7);
  await p.click("#workspaceChatBtn");
  await emit(fixture("WAITING_APPROVAL"));
  await snap("aprobar");
  await p.click("#composerPermissions");
  await p.click("#chatAllowWriteChk");
  assert((await p.isDisabled("#approvePlanBtn")) && !(await p.isChecked("#chatNetworkChk")));
  await p.click("#chatAllowWriteChk");
  await p.click("#chatNetworkChk");
  await p.click("#permissionSheet .sheet-body [data-dismiss]");
  assert(await p.isEnabled("#approvePlanBtn"));
  await Promise.all([p.waitForRequest((r) => r.url() === host + "/api/chat"), p.click("#approvePlanBtn")]);
  await p.waitForTimeout(100);
  assert.deepEqual(errors, []);
  const [endpoint, body] = writes.shift();
  assert.equal(endpoint, "/api/chat");
  assert.equal(body.plan_id, "plan");
  assert.equal(body.action, "approve");
  assert(body.allow_write && body.allow_network && body.revision === 1);
  assert.deepEqual(writes, []);
  assert.deepEqual(errors, []);
  await p.close();
  console.log("OK", width, height);
}
(async () => {
  if (out) fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch();
  try {
    for (const [w, h] of [
      [320, 568],
      [390, 844],
      [768, 1024],
      [1366, 850],
    ])
      await test(b, w, h);
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
