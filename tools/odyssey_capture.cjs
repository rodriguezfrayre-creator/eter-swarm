// Isolated single-use preview, adapted from .eter's app-preview/server.py.
// Local projects run at a synthetic origin with a read-only resource allowlist.
// Remote HTML is already fetched and checked by the server. No scripts or network.
const { chromium } = require("playwright");
const fs = require("node:fs/promises"),
  path = require("node:path");
async function run(spec) {
  const browser = await chromium.launch({
    args: ["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"],
  });
  try {
    const mobile = spec.device === "mobile";
    const context = await browser.newContext({
      viewport: mobile ? { width: 390, height: 844 } : { width: 1280, height: 800 },
      isMobile: mobile,
      hasTouch: mobile,
      deviceScaleFactor: 1,
      serviceWorkers: "block",
      acceptDownloads: false,
      javaScriptEnabled: !spec.page,
    });
    const origin = "https://preview.invalid";
    await context.routeWebSocket("**/*", (ws) => {
      if (spec.state && ws.url() === "wss://preview.invalid/ws")
        ws.send(JSON.stringify({ type: "state", state: spec.state }));
      else ws.close();
    });
    await context.route("**/*", async (route) => {
      try {
        const req = route.request(),
          u = new URL(req.url());
        if (u.origin !== origin || req.method() !== "GET") return route.abort();
        const name = decodeURIComponent(u.pathname);
        if (spec.page) {
          if (name !== "/" || req.resourceType() !== "document") return route.abort();
          return route.fulfill({
            contentType: "text/html; charset=utf-8",
            body: spec.page.html,
            headers: {
              "Content-Security-Policy":
                "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'",
            },
          });
        }
        if (
          name !== "/" &&
          (!/\.(html?|css|m?js|svg|png|gif|webp|ico|jpe?g|woff2?|ttf|avif)$/i.test(name) ||
            name.split("/").some((s) => s.startsWith(".")) ||
            name.includes("\\"))
        )
          return route.abort();
        if (spec.port) {
          const res = await route.fetch({
            url: "http://127.0.0.1:" + spec.port + u.pathname + u.search,
            maxRedirects: 0,
            timeout: 6000,
          });
          if (!res.ok()) return route.abort();
          return route.fulfill({ response: res });
        }
        let relative = name === "/" ? "index.html" : name.slice(1);
        if (spec.state) relative = relative.replace(/^static\//, "");
        const file = await fs.realpath(path.join(spec.root, relative));
        if (!file.startsWith(spec.root + path.sep) || (await fs.stat(file)).size > 10000000)
          return route.abort();
        await route.fulfill({ path: file });
      } catch {
        await route.abort().catch(() => {});
      }
    });
    const page = await context.newPage();
    page.setDefaultTimeout(9500);
    await page.goto(origin + "/", { waitUntil: "domcontentloaded" });
    await page.evaluate(() => Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 2300))]));
    if (spec.state) await page.waitForSelector("#studioProjectsList [aria-current]", { state: "attached" });
    await page.waitForTimeout(350);
    const text = (await page.locator("body").innerText()).slice(0, 2500);
    const png = await page.screenshot({ type: "png", animations: "disabled" });
    process.stdout.write(JSON.stringify({ text, png: png.toString("base64") }));
  } finally {
    await browser.close();
  }
}
(async () => {
  let s = "";
  for await (const c of process.stdin) s += c;
  await run(JSON.parse(s));
})().catch((err) => {
  console.error(err.message);
  process.exitCode = 1;
});
