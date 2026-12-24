import asyncio
import json
import shutil
import subprocess

import pytest

import visual_review
import worker_tools


def test_selects_static_pages_and_index_for_changed_assets(tmp_path, monkeypatch):
    (tmp_path / "public").mkdir()
    (tmp_path / "public/index.html").touch()
    (tmp_path / "guide.htm").touch()

    async def run(root, pages):
        assert root == tmp_path
        assert pages == ["public/index.html", "guide.htm"]
        return {"checked": pages, "issues": ["guide.htm (320x568) · Página vacía"]}

    monkeypatch.setattr(visual_review, "_run", run)
    result = asyncio.run(visual_review.review(
        tmp_path, ["guide.htm", "removed.js", "guide.htm", "deleted.html", "README.md"],
    ))
    assert result == {
        "ok": False,
        "issues": ["guide.htm (320x568) · Página vacía"],
        "checked": ["public/index.html", "guide.htm"],
    }


def test_skips_swarm_and_unrelated_changes(tmp_path, monkeypatch):
    async def unexpected(*args):
        pytest.fail("Playwright should not be started")

    monkeypatch.setattr(visual_review, "_run", unexpected)
    expected = {"ok": True, "issues": [], "checked": []}
    assert asyncio.run(visual_review.review(tmp_path, ["README.md"])) == expected
    (tmp_path / "static").mkdir()
    for name in ("server.py", "hierarchy.py", "static/app.js", "static/index.html"):
        (tmp_path / name).touch()
    assert asyncio.run(visual_review.review(tmp_path, ["static/index.html"])) == expected


def test_rejects_paths_and_limits_work(tmp_path, monkeypatch):
    (tmp_path / "real").mkdir()
    (tmp_path / "alias").symlink_to(tmp_path / "real")
    names = [f"page-{index}.html" for index in range(6)]
    for name in names:
        (tmp_path / name).touch()

    async def run(root, pages):
        assert pages == names[:4]
        return {"checked": pages, "issues": []}

    monkeypatch.setattr(visual_review, "_run", run)
    result = asyncio.run(visual_review.review(
        tmp_path, ["../private.html", "alias/index.html", "/private.html", *names],
    ))
    assert result["checked"] == names[:4]
    assert result["ok"] is False
    assert len(result["issues"]) == 2
    assert "private" not in str(result)


@pytest.mark.parametrize("error", [TimeoutError, OSError, ValueError])
def test_failure_returns_safe_diagnostic(tmp_path, monkeypatch, error):
    (tmp_path / "index.html").touch()

    async def fail(*args):
        raise error("PRIVATE CONTENT")

    monkeypatch.setattr(visual_review, "_run", fail)
    result = asyncio.run(visual_review.review(tmp_path, ["index.html"]))
    assert result["ok"] is False
    assert result["checked"] == []
    assert len(result["issues"]) == 1
    assert "PRIVATE CONTENT" not in str(result)


def test_runner_routes_and_diagnostics_without_browser(tmp_path):
    project = tmp_path / "site"
    project.mkdir()
    (project / "index.html").write_text("<p>PRIVATE HTML</p>")
    (project / "script.js").write_text("throw new Error('PRIVATE ERROR')")
    (project / ".secret.js").touch()
    external = tmp_path / "outside.js"
    external.write_text("PRIVATE FILE")
    (project / "link.js").symlink_to(external)
    (project / "dir").symlink_to(tmp_path, target_is_directory=True)
    (project / "hard.js").hardlink_to(external)
    script = worker_tools.STUDIO / "tools/visual_review.cjs"
    node = shutil.which("node")
    assert node is not None
    result = subprocess.run(
        [str(node), "-e", """
const assert = require("node:assert/strict");
const {run, readResource} = require(process.argv[1]);
const root = process.argv[2];
const frame = {};
const viewports = [];
const chromium = {
  async launch() {
    return {
      async newContext(options) {
        viewports.push(options.viewport);
        let routeHandler, exception;
        const page = {
          mainFrame: () => frame,
          async goto(url) {
            async function request(target, type) {
              let allowed = false;
              await routeHandler({
                request: () => ({
                  url: () => target, method: () => "GET",
                  resourceType: () => type, frame: () => frame,
                }),
                abort: async () => {},
                fulfill: async () => { allowed = true; },
              });
              return allowed;
            }
            assert(await request(url, "document"));
            const script = new URL("script.js", url).href;
            assert(await request(script, "script"));
            assert(!await request("https://external.invalid/script.js", "script"));
            assert(!await request(new URL("other.html", url).href, "document"));
            exception({exceptionDetails: {
              url: script, lineNumber: 2, text: "PRIVATE ERROR",
            }});
          },
          waitForTimeout: async () => {},
        };
        return {
          routeWebSocket: async () => {},
          addInitScript: async () => {},
          newPage: async () => page,
          route: async (_, handler) => { routeHandler = handler; },
          async newCDPSession() {
            return {
              on: (_, handler) => { exception = handler; },
              async send(method) {
                if (method === "Page.getFrameTree") return {frameTree: {frame: {id: "main"}}};
                if (method === "Page.createIsolatedWorld") return {executionContextId: 1};
                if (method === "Runtime.evaluate") {
                  return {result: {value: {overflow: options.viewport.width === 320 ? 80 : 0, empty: true}}};
                }
              },
            };
          },
          close: async () => {},
        };
      },
      close: async () => {},
    };
  },
};
(async () => {
  for (const name of ["../outside.js", ".secret.js", "link.js", "dir/outside.js", "hard.js"]) {
    await assert.rejects(readResource(root, name));
  }
  assert.equal((await readResource(root, "index.html")).contentType, "text/html; charset=utf-8");
  const result = await run({root, pages: ["index.html"]}, chromium);
  assert.deepEqual(viewports, [{width: 320, height: 568}, {width: 1280, height: 800}]);
  process.stdout.write(JSON.stringify(result));
})().catch(error => { console.error(error); process.exitCode = 1; });
""", str(script), str(project)],
        capture_output=True, text=True, check=True, timeout=10,
    )
    review = json.loads(result.stdout)
    assert review["checked"] == ["index.html"]
    assert len(review["issues"]) == 5
    assert "PRIVATE" not in result.stdout
    assert any("320x568" in issue and "80 px" in issue for issue in review["issues"])
    assert any("1280x800" in issue and "Página vacía" in issue for issue in review["issues"])
    assert any("script.js, línea 3" in issue for issue in review["issues"])
