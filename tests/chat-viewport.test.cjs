// From the repository root: node tests/chat-viewport.test.cjs
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const {createRequire} = require("node:module");
const {homedir} = require("node:os");
const path = require("node:path");
const {test} = require("node:test");

const tools = process.env.SWARM_TOOLS || path.join(homedir(), ".local/share/eter-swarm-tools");
const {JSDOM, VirtualConsole} = createRequire(path.join(tools, "package.json"))("jsdom");
const root = path.resolve(__dirname, "..");
const origin = "https://studio.test";

function localResource(url) {
  const {origin: resourceOrigin, pathname} = new URL(url);
  assert.equal(resourceOrigin, origin);
  assert.ok(pathname.startsWith("/static/"), pathname);
  return fs.readFileSync(path.join(root, pathname), "utf8");
}

function loadChat(t, {width = 390, height = 844} = {}) {
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", error => errors.push(error.message));
  const {window} = new JSDOM(localResource(origin + "/static/index.html"), {
    url: origin + "/?view=chat",
    runScripts: "outside-only",
    pretendToBeVisual: true,
    virtualConsole,
  });
  t.after(() => {
    window.close();
    assert.deepEqual(errors, []);
  });
  const {document} = window;
  const viewport = Object.assign(new window.EventTarget(), {
    width, height, scale: 1, offsetTop: 0, offsetLeft: 0,
  });
  const mobile = Object.assign(new window.EventTarget(), {
    media: "(max-width: 760px)", matches: width <= 760,
  });
  window.innerWidth = viewport.width;
  window.innerHeight = viewport.height;
  window.visualViewport = viewport;
  window.matchMedia = query => {
    assert.equal(query, mobile.media);
    return mobile;
  };
  let socket;
  window.WebSocket = class {
    constructor() { socket = this; }
    close() {}
  };
  const sends = [];
  window.fetch = async (url, options) => {
    if (url === "/api/chat/attachment-session") {
      return {ok: true, json: async () => ({formats: {}})};
    }
    assert.equal(url, "/api/chat");
    assert.equal(options.method, "POST");
    sends.push(JSON.parse(options.body));
    return {ok: true, json: async () => ({ok: true})};
  };

  for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
    const style = document.createElement("style");
    style.textContent = localResource(link.href);
    document.head.append(style);
  }
  for (const script of document.querySelectorAll("script[src]")) {
    window.eval(localResource(script.src));
  }

  const input = document.getElementById("chatInput");
  const composer = document.getElementById("chatComposerBox");
  const send = document.getElementById("chatSendBtn");

  function resizeVisual(height) {
    viewport.height = height;
    viewport.dispatchEvent(new window.Event("resize"));
  }

  return {
    document,
    input,
    send,
    sends,
    connect() {
      socket.onmessage({data: JSON.stringify({type: "state", state: {
        active_project: {id: "example", name: "Proyecto de prueba", cwd: "/example"},
        projects: [],
        config: {theme: "sekai-eter", branding: {}},
        chat_messages: [],
        slots: [],
        orchestration: {state: "IDLE", allow_network: false},
      }})});
    },
    type(value) {
      input.value = value;
      input.dispatchEvent(new window.InputEvent("input", {bubbles: true, data: value}));
    },
    pressEnter(options) {
      return input.dispatchEvent(new window.KeyboardEvent("keydown", {
        key: "Enter", bubbles: true, cancelable: true, ...options,
      }));
    },
    resizeVisual,
    scrollVisual(offsetTop) {
      viewport.offsetTop = offsetTop;
      viewport.dispatchEvent(new window.Event("scroll"));
    },
    rotate(width, height) {
      window.innerWidth = viewport.width = width;
      window.innerHeight = height;
      const matches = width <= 760;
      if (mobile.matches !== matches) {
        mobile.matches = matches;
        mobile.dispatchEvent(new window.Event("change"));
      }
      window.dispatchEvent(new window.Event("orientationchange"));
      window.dispatchEvent(new window.Event("resize"));
      resizeVisual(height);
    },
    assertComposerInChat() {
      assert.equal(document.body.dataset.view, "chat");
      assert.ok(document.querySelector("#view-chat.is-visible").contains(composer));
      assert.equal(composer.hidden, false);
      assert.notEqual(window.getComputedStyle(composer).display, "none");
      assert.ok(composer.contains(send));
      assert.equal(send.hidden, false);
      assert.notEqual(window.getComputedStyle(send).display, "none");
      assert.notEqual(window.getComputedStyle(document.getElementById("chatFeed")).display, "none");
    },
    studioHeight: () => document.body.style.getPropertyValue("--studio-height"),
    studioTop: () => document.body.style.getPropertyValue("--studio-top"),
    feedPaddingBlock: () => window.getComputedStyle(document.getElementById("chatFeed")).paddingBlock,
    fit: () => document.body.hasAttribute("data-fit-viewport"),
    compact: () => document.body.hasAttribute("data-compact-viewport"),
  };
}

test("portrait resizes and restores the chat across three keyboard cycles", t => {
  const chat = loadChat(t);
  assert.equal(chat.studioHeight(), "844px");
  chat.assertComposerInChat();
  for (const height of [441, 440, 280]) {
    chat.input.focus();
    chat.resizeVisual(height);
    chat.scrollVisual(27);
    assert.equal(chat.document.activeElement, chat.input);
    assert.equal(chat.studioHeight(), height + "px");
    assert.equal(chat.studioTop(), "27px");
    assert.equal(chat.compact(), height <= 440);
    chat.assertComposerInChat();

    chat.input.blur();
    assert.notEqual(chat.document.activeElement, chat.input);
    assert.equal(chat.studioHeight(), height + "px");
    chat.resizeVisual(844);
    chat.scrollVisual(0);
    assert.equal(chat.studioHeight(), "844px");
    assert.equal(chat.studioTop(), "0px");
    assert.equal(chat.compact(), false);
    chat.assertComposerInChat();
  }
});

test("a focused composer still gets the visible height after rotation past 760px", t => {
  const chat = loadChat(t);
  chat.input.focus();
  chat.resizeVisual(310);
  chat.rotate(740, 390);
  chat.resizeVisual(205);
  assert.equal(chat.studioHeight(), "205px");

  chat.rotate(844, 390);
  chat.resizeVisual(205);
  assert.equal(chat.document.activeElement, chat.input);
  chat.assertComposerInChat();
  // jsdom has no layout. The studio shell uses this property before falling
  // back to 100dvh, which can still be 390px in a visual-viewport-only resize.
  assert.equal(chat.studioHeight(), "205px");
  assert.equal(chat.compact(), true);
  assert.equal(chat.feedPaddingBlock(), "6px");
  chat.scrollVisual(36);
  assert.equal(chat.studioTop(), "36px");

  chat.input.blur();
  chat.resizeVisual(390);
  assert.equal(chat.fit(), false);
  assert.equal(chat.compact(), false);
  assert.equal(chat.studioHeight(), "");
  assert.equal(chat.studioTop(), "");

  chat.scrollVisual(0);
  chat.rotate(390, 844);
  assert.equal(chat.fit(), true);
  assert.equal(chat.studioHeight(), "844px");
  assert.equal(chat.studioTop(), "0px");
});

test("typing and sending work while the mobile viewport is reduced", async t => {
  const chat = loadChat(t);
  chat.connect();
  chat.input.focus();
  chat.resizeVisual(280);
  chat.type("Primera línea\nSegunda línea");
  assert.equal(chat.input.value, "Primera línea\nSegunda línea");
  assert.equal(chat.send.disabled, false);
  assert.equal(chat.pressEnter({shiftKey: true}), true);
  assert.equal(chat.pressEnter({isComposing: true}), true);
  assert.deepEqual(chat.sends, []);

  chat.send.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(chat.sends.length, 1);
  assert.equal(chat.sends[0].message, "Primera línea\nSegunda línea");
  assert.equal(chat.sends[0].allow_network, false);
  assert.equal(chat.input.value, "");
  assert.equal(chat.studioHeight(), "280px");
  chat.assertComposerInChat();
});

test("desktop keeps its normal layout and sends with Enter", async t => {
  const chat = loadChat(t, {width: 1366, height: 850});
  chat.connect();
  chat.assertComposerInChat();
  chat.input.focus();
  chat.type("Mensaje de escritorio");
  assert.equal(chat.pressEnter(), false);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(chat.sends.length, 1);
  assert.equal(chat.sends[0].message, "Mensaje de escritorio");
  assert.equal(chat.input.value, "");
  chat.input.blur();
  assert.equal(chat.fit(), false);
  assert.equal(chat.compact(), false);
  assert.equal(chat.studioHeight(), "");
  assert.equal(chat.studioTop(), "");
  chat.assertComposerInChat();
});
