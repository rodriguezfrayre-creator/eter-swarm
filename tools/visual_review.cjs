"use strict";

const fs = require("node:fs/promises");
const { constants } = require("node:fs");
const path = require("node:path");

const origin = "https://visual-review.invalid";
const sizes = [{ width: 320, height: 568 }, { width: 1280, height: 800 }];
const mime = new Map(Object.entries({
  ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
  ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript",
  ".cjs": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png",
  ".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".webp": "image/webp",
  ".avif": "image/avif", ".gif": "image/gif", ".ico": "image/x-icon",
  ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf",
}));
const headers = {
  "X-Content-Type-Options": "nosniff",
  "X-DNS-Prefetch-Control": "off",
  "Referrer-Policy": "no-referrer",
  "Content-Security-Policy": [
    "default-src 'none'", "script-src 'self' 'unsafe-inline'",
    "style-src 'self' 'unsafe-inline'", "img-src 'self' data:",
    "font-src 'self' data:", "base-uri 'none'", "form-action 'none'",
    "sandbox allow-scripts allow-same-origin",
  ].join("; "),
};
const maxFileBytes = 4 * 1024 * 1024;

function segments(name) {
  const parts = name.split("/");
  if (/[\\:\x00-\x1f\x7f]/.test(name) || parts.some(part => !part || part.startsWith("."))) {
    throw new Error("Invalid resource path");
  }
  return parts;
}

// Open each component relative to an already-open directory on the Swarm Linux host.
// O_NOFOLLOW covers directory and file links, including replacements during the audit.
async function readResource(root, name, budget) {
  const parts = [...root.split("/").filter(Boolean), ...segments(name)];
  const contentType = mime.get(path.extname(name).toLowerCase());
  if (!contentType) throw new Error("Unsupported resource");
  const noFollow = constants.O_RDONLY | constants.O_NOFOLLOW;
  const directory = noFollow | constants.O_DIRECTORY;
  let handle = await fs.open("/", directory);
  try {
    for (const [index, part] of parts.entries()) {
      const flags = index === parts.length - 1 ? noFollow | constants.O_NONBLOCK : directory;
      const next = await fs.open(`/proc/self/fd/${handle.fd}/${part}`, flags);
      const previous = handle;
      handle = next;
      await previous.close();
    }
    const stat = await handle.stat();
    if (!stat.isFile() || stat.nlink !== 1 || stat.size > maxFileBytes) {
      throw new Error("Invalid resource");
    }
    if (budget && (budget.bytes -= stat.size) < 0) throw new Error("Resource budget");
    const body = Buffer.alloc(stat.size);
    const { bytesRead } = await handle.read(body, 0, body.length, 0);
    return { contentType, body: body.subarray(0, bytesRead) };
  } finally {
    await handle.close();
  }
}

function inspectDocument() {
  const { documentElement, body } = document;
  const width = documentElement.clientWidth;
  const scrollWidth = (document.scrollingElement || documentElement).scrollWidth;
  const overflow = Math.max(0, scrollWidth - width);
  if (!body) return { overflow, empty: true };

  const visible = rect => rect.width > 0 && rect.height > 0 && rect.right > 0
    && rect.left < width && rect.bottom > 0;
  const walker = document.createTreeWalker(body, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.nodeType === Node.TEXT_NODE) {
      if (!node.data.trim() || /^(SCRIPT|STYLE|TEMPLATE|NOSCRIPT)$/.test(node.parentElement.tagName)) continue;
      if (!node.parentElement.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
      range.selectNodeContents(node);
      if (Array.from(range.getClientRects()).some(visible)) return { overflow, empty: false };
    } else if (node.checkVisibility({ opacityProperty: true, visibilityProperty: true })
      && visible(node.getBoundingClientRect())) {
      if (node.matches("img") && node.complete && node.naturalWidth) return { overflow, empty: false };
      if (node.matches("svg, canvas, video, input:not([type=hidden]), select, textarea, button")
        || getComputedStyle(node).backgroundImage !== "none") return { overflow, empty: false };
    }
  }
  return { overflow, empty: true };
}

function typography() {
  // Only direct text with a solid, opaque background. Ignore gradients and image fills.
  const lum = rgb => rgb.map(n => n/255).map(n => n <= .04045 ? n/12.92 : ((n+.055)/1.055)**2.4)
    .reduce((a,n,i) => a+n*[.2126,.7152,.0722][i],0);
  const color = s => s.match(/^rgb\(\d+, \d+, \d+\)$/) ? s.match(/\d+/g).map(Number) : null;
  let faint=0, tiny=0, count=0;
  if (!document.body) return {faint,tiny};
  const texts=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  for (let node=texts.nextNode(); node && count++<500; node=texts.nextNode()) {
    const el=node.parentElement;
    if (!el || !node.textContent.trim() || !el.checkVisibility({opacityProperty:true,visibilityProperty:true})) continue;
    const style=getComputedStyle(el), fg=color(style.color), bg=color(style.backgroundColor);
    if (parseFloat(style.fontSize)<11) tiny++;
    if (!fg || !bg || style.backgroundImage!=="none" || style.textShadow!=="none") continue;
    const a=lum(fg), b=lum(bg);
    if ((Math.max(a,b)+.05)/(Math.min(a,b)+.05)<2) faint++;
  }
  return {faint,tiny};
}

async function inspectPage(browser, root, name, viewport, issues, proofs) {
  const label = `${name} (${viewport.width}x${viewport.height})`;
  const pageURL = origin + "/" + segments(name).map(encodeURIComponent).join("/");
  const context = await browser.newContext({
    viewport, serviceWorkers: "block", acceptDownloads: false,
  });
  const errors = new Set();
  const mount = /^(static|public|dist|build)\//.exec(name)?.[0];
  const budget = { bytes: 16 * 1024 * 1024 };
  let requestCount = 0;
  let missingAsset = false;
  let budgetExceeded = false;
  try {
    await context.routeWebSocket("**/*", ws => ws.close());
    await context.addInitScript(() => {
      // Peer connections can bypass HTTP request interception.
      for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection"]) {
        Object.defineProperty(window, name, { value: undefined, configurable: false });
      }
    });
    const page = await context.newPage();
    const served = new Map([[pageURL, name]]);
    await context.route("**/*", async route => {
      const request = route.request();
      const url = new URL(request.url());
      const type = request.resourceType();
      if (url.origin !== origin || request.method() !== "GET") return route.abort();
      try {
        if (type === "document") {
          if (request.url() !== pageURL || request.frame() !== page.mainFrame()) return await route.abort();
        } else if (!["stylesheet", "script", "image", "font"].includes(type)) {
          return await route.abort();
        }
        if (++requestCount > 128) {
          budgetExceeded = true;
          return await route.abort();
        }
        const requested = decodeURIComponent(url.pathname.slice(1));
        segments(requested);
        const relative = mount && !requested.startsWith(mount) ? mount + requested : requested;
        const resource = await readResource(root, relative, budget);
        if (type === "script") served.set(request.url(), relative);
        await route.fulfill({ ...resource, headers });
      } catch {
        if (budget.bytes < 0) budgetExceeded = true;
        if (type === "script" || type === "stylesheet") missingAsset = true;
        await route.abort().catch(() => {});
      }
    });
    const session = await context.newCDPSession(page);
    session.on("Runtime.exceptionThrown", ({ exceptionDetails: details }) => {
      if (errors.size >= 4) return;
      const location = [details, ...(details.stackTrace?.callFrames || [])]
        .find(frame => served.has(frame.url) && Number.isSafeInteger(frame.lineNumber));
      // Browser error messages, console output and stack text may contain private data.
      errors.add(location
        ? `Error JavaScript en ${served.get(location.url)}, línea ${location.lineNumber + 1}. Revisa la excepción en esa línea.`
        : "Error JavaScript sin ubicación local. Revisa las excepciones y promesas rechazadas durante la carga.");
    });
    await session.send("Runtime.enable");
    await page.goto(pageURL, { waitUntil: "load", timeout: 3000 });
    await page.waitForTimeout(200);

    // Measure in an isolated world so project scripts cannot replace the DOM APIs.
    const { frameTree } = await session.send("Page.getFrameTree");
    const { executionContextId } = await session.send("Page.createIsolatedWorld", {
      frameId: frameTree.frame.id,
    });
    const measurement = await session.send("Runtime.evaluate", {
      expression: `(${inspectDocument.toString()})()`,
      contextId: executionContextId, returnByValue: true,
    });
    const { overflow, empty } = measurement.result.value;
    if (proofs) {
      const sample=await session.send("Runtime.evaluate", {
        expression: `(${typography.toString()})()`, contextId:executionContextId,returnByValue:true
      });
      const {faint,tiny}=sample.result.value;
      const image=await page.screenshot({type:"png",animations:"disabled",timeout:3000});
      await fs.writeFile("frame-"+proofs.length+".png",image,{flag:"wx",mode:0o600});
      proofs.push({width:viewport.width,faint,tiny});
      if (faint) issues.push(label+" · Contraste muy bajo en "+faint+" textos sobre fondo sólido. Ajusta el color.");
    }
    if (overflow > 1) {
      issues.push(`${label} · Desbordamiento horizontal de ${overflow} px. Revisa anchos fijos y mínimos de flex o grid.`);
    }
    if (empty) {
      issues.push(`${label} · Página vacía. Comprueba que el contenido del body sea visible y que se monte la interfaz.`);
    }
    return !budgetExceeded;
  } catch {
    issues.push(`${label} · No se pudo medir la página. Comprueba el HTML, sus recursos locales y los scripts de inicio.`);
    return false;
  } finally {
    if (missingAsset) issues.push(`${label} · Una hoja de estilos o un script local no cargó. Revisa sus rutas y enlaces.`);
    if (budgetExceeded) issues.push(`${label} · Se superó el límite de recursos. Reduce el número o el tamaño de los archivos.`);
    for (const error of errors) issues.push(`${label} · ${error}`);
    await context.close();
  }
}

async function run(spec, chromium) {
  if (!Array.isArray(spec.pages) || spec.pages.length > 4 || !path.isAbsolute(spec.root)) {
    throw new Error("Invalid review input");
  }
  const browser = await chromium.launch({
    timeout: 6000,
    args: [
      "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND",
      "--proxy-server=http://visual-proxy.invalid:9", "--proxy-bypass-list=<-loopback>",
      "--disable-quic", "--disable-features=Prerender2,SpeculationRulesPrefetch",
      "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    ],
  });
  const result = { checked: [], issues: [] };
  if (spec.design) result.proofs=[];
  try {
    for (const name of spec.pages) {
      const checks = [];
      for (const viewport of sizes) {
        checks.push(await inspectPage(browser, spec.root, name, viewport, result.issues, result.proofs));
      }
      if (checks.every(Boolean)) result.checked.push(name);
    }
    return result;
  } finally {
    await browser.close();
  }
}

module.exports = { readResource, run };

if (require.main === module) {
  (async () => {
    let input = "";
    for await (const chunk of process.stdin) {
      input += chunk;
      if (input.length > 16384) throw new Error("Invalid review input");
    }
    const { chromium } = require(process.argv[2]);
    process.stdout.write(JSON.stringify(await run(JSON.parse(input), chromium)));
  })().catch(() => { process.exitCode = 1; });
}
