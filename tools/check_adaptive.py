"""Offline probes with the installed compilers and browser. Run from project root."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mission_checks
import visual_review
from tools import workspace_exec


async def main():
    checks = []
    samples = [
        (
            "Bar.qml",
            "import QtQuick\nRectangle { width: }",
            "import QtQuick\nRectangle { width: 42 }",
        ),
        ("app.tsx", "const a = ;", "const a = <div>OK</div>;"),
        ("total.py", "def total(a, b): return a-b", "def total(a, b): return a+b"),
        ("total.cjs", "module.exports = (a,b) => a-b", "module.exports = (a,b) => a+b"),
        (
            "index.html",
            '<h1 style="color:#fefefe;background:#fff">Example</h1>',
            '<h1 style="color:#111;background:#fff">Example</h1>',
        ),
    ]
    for name, bad, good in samples:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            if name == "total.py":
                (root / "test_total.py").write_text(
                    "from total import total\ndef test_add(): assert total(3,4)==7"
                )
            if name == "total.cjs":
                (root / "total.test.cjs").write_text(
                    "const assert=require('node:assert'); assert.equal(require('./total.cjs')(3,4),7)"
                )
            token = visual_review.direction.set(
                {"palette": ["#ffffff"]} if name == "index.html" else None
            )
            try:
                for content, expected in ((bad, False), (good, True)):
                    (root / name).write_text(content)
                    report = await mission_checks.verify(root, [name], root, [])
                    print(name, json.dumps(report, ensure_ascii=False))
                    assert report["ok"] == expected
                    if name == "index.html":
                        assert len(report["visual"]) == 2 and all(
                            "1/1" in line for line in report["visual"]
                        )
                    if expected:
                        assert report["checked"]
                    checks.append(name)
            finally:
                visual_review.direction.reset(token)

    with tempfile.TemporaryDirectory() as root:
        code, text = workspace_exec.run(
            root, False, 'python3 -c \'print("a"*20000+"MIDDLE"+"b"*20000)\''
        )
        assert code == 0 and len(text.encode()) < 6000
        key = next(reversed(workspace_exec._history))
        assert workspace_exec.read_range(key, 20000).startswith("MIDDLE")
        print("MCP", len(text.encode()), "bytes, original recuperado")
    print(len(checks), "casos y una salida larga correctos")


if __name__ == "__main__":
    asyncio.run(main())
