"use strict";
// Isolated page: files come from disk, the API and the socket are simulated with fictitious data.
const path = require("node:path");
const {createRequire} = require("node:module");
const tools = process.env.SWARM_TOOLS || path.join(require("node:os").homedir(), ".local/share/eter-swarm-tools");
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(tools, "browsers");
const {chromium} = createRequire(path.join(tools, "package.json"))("playwright");
const root = process.env.CONTRAST_STATIC || path.join(__dirname, "..", "static");

function fixture({theme = "sekai-eter", custom = {}, flow = "IDLE", extra = {}} = {}) {
  const tasks = [{task_id:"t1", role:"Worker", instruction:"Tarea de ensayo", dependencies:[], output:null,
    status:flow === "COMPLETED" ? "done" : "pending"}];
  return {
    active_project:{id:"example",name:"Proyecto de ensayo",cwd:"/example"}, projects:[], thread_id:"main",
    config:{theme,branding:{},custom_theme:custom}, chat_messages:[], agents:[],
    slots:[1,2,3].map(id => ({id, code:"UNIT-0"+id, name:"Unidad "+id, role:"Prueba", provider:"codex", recommended:{},
      runtime:{auth:{logged_in:true}}, quota:{available:true,primary_free:80,secondary_free:90}})),
    orchestration:{state:flow, plan:flow === "IDLE" ? null : {plan_id:"demo",objective:"Prueba",tasks}, revision:1,
      events:[], leader_id:1, critic_id:2, allow_write:true, allow_network:false, busy:false, ...extra},
  };
}

async function open(browser, {width, state, colorScheme = "light"}) {
  const page = await browser.newPage({viewport:{width,height:850}, serviceWorkers:"block", colorScheme});
  page.setDefaultTimeout(5000);
  page.errors = [];
  page.writes = [];
  page.on("pageerror", error => page.errors.push(error.message));
  await page.route("**/*", async route => {
    const request = route.request(), {origin,pathname} = new URL(request.url());
    if (origin !== "https://studio.test") return route.abort();
    if (pathname === "/api/chat/attachment-session") return route.fulfill({json:{formats:{}}});
    if (pathname === "/api/state") return route.fulfill({json:page.state});
    if (pathname.startsWith("/api/")) {
      const body = request.postDataJSON();
      page.writes.push({pathname, body});
      if (pathname === "/api/theme/custom") {
        page.state.config.custom_theme = body.overrides;
        return route.fulfill({json:{ok:true,custom_theme:body.overrides}});
      }
      return route.fulfill({json:{ok:true}});
    }
    const file = pathname === "/" ? "index.html" : pathname.slice("/static/".length);
    return route.fulfill({path:path.join(root, file)});
  });
  await page.addInitScript(() => {
    window.WebSocket = class {
      constructor() {
        this.readyState = 1;
        window.pushState = state => this.onmessage({data:JSON.stringify({type:"state",state})});
      }
      close() {}
    };
  });
  await page.goto("https://studio.test/?view=chat");
  await push(page, state);
  await page.evaluate(() => document.fonts.ready);
  // Measure the resting colors, not a transition frame.
  await page.addStyleTag({content:"*,*::before,*::after{transition:none!important;animation:none!important}"});
  return page;
}

async function push(page, state) {
  page.state = structuredClone(state);
  await page.evaluate(value => window.pushState(value), state);
}

async function openAgent(page) {
  await page.evaluate(() => document.querySelector("[data-agent-add]").click());
  await page.waitForSelector("#accountDialog[open]");
}

async function openThemes(page) {
  await page.evaluate(() => document.querySelector('[data-section="supervisor"]').click());
  await page.click('#settingsMenu [data-settings-subtab="themes"]');
  await page.waitForSelector("#saveThemeStudioBtn", {state:"visible"});
}

module.exports = {chromium, fixture, open, push, openAgent, openThemes};
