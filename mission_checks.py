"""Bounded checks for a staged mission. Project code never runs in the API process."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shlex
import signal
import sys
import uuid
from pathlib import Path

import worker_tools

NODE = worker_tools.TOOL_HOME / "node_modules/.bin/node"


def new_key():
    return uuid.uuid4().hex


def storage(pid, key):
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("Invalid workspace identifier")
    base = (
        Path.home()
        / ".local/state/eter-swarm/missions"
        / hashlib.sha256(pid.encode()).hexdigest()
    )
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return base / key


def checks_for(project):
    return [str(item) for item in project.get("quality_gates", []) if str(item).strip()]


async def command(argv, root, limit=40, env=None):
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=root,
        env=env or {"LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"},
        start_new_session=True,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    async def read():
        tail = b""
        while chunk := await proc.stdout.read(8192):
            tail = (tail + chunk)[-4096:]
        return await proc.wait(), tail.decode(errors="replace")

    try:
        return await asyncio.wait_for(read(), limit)
    finally:
        if proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()


def gate(root, original, line):
    # No user shell. Run checks with read-only inputs in private network and PID namespaces.
    parts = shlex.split(line)
    if not parts or len(parts) > 35:
        raise ValueError()
    path = Path(original) / ".venv"
    exe = parts.pop(0)
    py = path / "bin/python"
    if (
        exe == "pytest"
        and not py.is_file()
        and (worker_tools.TOOL_HOME / "python/bin/pytest").is_file()
    ):
        path = worker_tools.TOOL_HOME / "python"
        py = path / "bin/python"
    mounts = ["--ro-bind", str(NODE.resolve()), "/kit/node"] if NODE.is_file() else []
    if exe in ("pytest", "python", "python3", ".venv/bin/python", ".venv/bin/pytest"):
        if exe.endswith("pytest"):
            parts = ["-m", "pytest", *parts]
        if parts[:2] not in (
            ["-m", "pytest"],
            ["-m", "py_compile"],
            ["-m", "unittest"],
        ):
            raise ValueError()
        if py.is_file() and not path.is_symlink():
            mounts += ["--ro-bind", str(path), "/venv"]
            runtime = py.resolve().parent.parent
            if not runtime.is_relative_to("/usr"):
                if not runtime.is_relative_to(Path.home() / ".local/share/uv/python"):
                    raise ValueError()
                runtime = Path.home() / ".local/share/uv/python"
                mounts += ["--ro-bind", str(runtime), str(runtime)]
            argv = ["/venv/bin/python", *parts]
        else:
            argv = ["/usr/bin/python3", *parts]
    elif (
        exe == "__qml"
        and parts
        and all(p.startswith("./") and p.endswith(".qml") for p in parts)
    ):
        argv = [
            "/usr/lib/qt6/bin/qmllint",
            "--ignore-settings",
            "--max-warnings",
            "-1",
            *parts,
        ]
    elif exe == "__ts" and parts and all(p.startswith("./") for p in parts):
        lib = worker_tools.TOOL_HOME / "node_modules/typescript/lib/typescript.js"
        if not lib.is_file() or not NODE.is_file():
            raise ValueError()
        mounts += ["--ro-bind", str(lib.resolve()), "/kit/ts.js"]
        argv = [
            "/kit/node",
            "--max-old-space-size=256",
            "-e",
            """
const ts=require('/kit/ts.js'), fs=require('fs');
for (const name of process.argv.slice(1)) {
 const src=ts.createSourceFile(name,fs.readFileSync(name,'utf8'),ts.ScriptTarget.Latest,true);
 for (const d of src.parseDiagnostics.slice(0,3)) {
  console.error("TS"+d.code+" line "+(1+src.getLineAndCharacterOfPosition(d.start||0).line));
  process.exitCode=1;
 }
}
""",
            *parts,
        ]
    elif exe == "node" and parts and parts[0] in ("--check", "--test"):
        mounts += ["--ro-bind", str(NODE.resolve()), "/node"]
        argv = ["/node", *parts]
    else:
        raise ValueError()
    return [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/venv/bin:/kit:/usr/bin",
        "--setenv",
        "PYTHONPYCACHEPREFIX",
        "/tmp/pycache",
        "--setenv",
        "PYTEST_ADDOPTS",
        "-p no:cacheprovider",
        "--ro-bind",
        str(root),
        "/work",
        *mounts,
        "--chdir",
        "/work",
        "--",
        *argv,
    ]


async def verify(root, changes, original, gates):

    checked, issues, kinds = [], [], set()
    frames = []

    def problem(group, reason):
        kinds.add(group)
        if len(issues) < 10:
            issues.append(reason[:230])

    if len(changes) > 400:
        problem("limits", "Demasiados archivos para validar automáticamente.")
    for name in changes[:400]:
        p = root / name
        if not p.exists():
            continue
        if p.is_symlink() or not p.resolve().is_relative_to(root):
            problem("limits", "Ruta no segura en la copia.")
            continue
        suffix = p.suffix.lower()
        if suffix == ".py":
            code, err = await command(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    "import sys;compile(open(sys.argv[1],'rb').read(),sys.argv[1],'exec')",
                    str(p),
                ],
                root,
                10,
            )
            if code:
                problem(
                    "python",
                    f"{name} · Python, línea "
                    + next(iter(re.findall(r"line (\d+)", err)), "?"),
                )
            else:
                checked.append("Python")
        elif suffix in (".js", ".cjs", ".mjs"):
            code, err = await command([str(NODE), "--check", str(p)], root, 10)
            if code:
                problem(
                    "javascript",
                    f"{name} · JavaScript, línea "
                    + next(iter(re.findall(r":(\d+)", err)), "?"),
                )
            else:
                checked.append("JavaScript")
        elif suffix == ".json":
            try:
                json.loads(p.read_bytes())
            except ValueError:
                problem("json", name + " · JSON inválido")
            else:
                checked.append("JSON")
    for ext, tag, label in (
        ((".qml",), "__qml", "QML"),
        ((".ts", ".tsx", ".jsx", ".cts", ".mts"), "__ts", "TypeScript/JSX"),
    ):
        group = [
            n
            for n in changes[:400]
            if Path(n).suffix.lower() in ext and (root / n).is_file()
        ]
        for i in range(0, len(group), 30):
            if issues:
                break
            chunk = group[i : i + 30]
            try:
                argv = gate(
                    root, original, shlex.join([tag, *("./" + n for n in chunk)])
                )
                code, err = await command(argv, root, 25)
            except (ValueError, OSError, TimeoutError):
                problem("config", f"No se pudo ejecutar el analizador de {label}.")
                break
            if code:
                line = next(iter(re.findall(r"(?:line |:)([0-9]+)", err)), "?")
                problem(
                    "syntax",
                    f"{label} · {', '.join(chunk[:3])} · línea {line}. Revisa la sintaxis y el analizador.",
                )
            else:
                checked.append(label)
    if not issues and any(
        Path(n).suffix.lower() in (".html", ".htm", ".css", ".js", ".mjs")
        for n in changes
    ):
        if worker_tools.studio_project(str(root)):
            code, _ = await command(
                [str(NODE), str(worker_tools.STUDIO / "tools/check_workbench.cjs")],
                root,
                100,
                worker_tools.environment(
                    root, {"PATH": "/usr/bin:/bin", "HOME": str(Path.home())}
                ),
            )
            if code:
                problem(
                    "visual",
                    "Falló la revisión visual del Swarm. Comprueba tools/check_workbench.cjs.",
                )
            else:
                checked.append("Swarm · 4 pantallas")
        else:
            import visual_review

            visual = await visual_review.review(root, changes)
            frames = visual.get("visual", [])
            if visual["checked"]:
                checked.append("Móvil y escritorio · Chromium")
            checked.extend(visual["checked"])
            if not visual["ok"]:
                for issue in visual["issues"] or ["No se completó la revisión visual."]:
                    problem("visual", str(issue))
    auto = []
    if not issues and not gates:
        # Only discover standard suites, always inside the existing isolated gate.
        if any(n.endswith(".py") for n in changes):
            if (
                any(root.glob("test_*.py"))
                or any(root.glob("tests/**/test_*.py"))
                or any(root.glob("tests/**/*_test.py"))
            ):
                auto.append("pytest -q")
        if any(n.endswith((".js", ".cjs", ".mjs")) for n in changes):
            if any(
                any(root.glob(g))
                for g in ("*.test.*js", "test/**/*.test.*js", "tests/**/*.test.*js")
            ):
                auto.append("node --test")
    if not issues:
        for index, line in enumerate(gates or auto, 1):
            try:
                argv = gate(root, original, line)
            except ValueError:
                problem(
                    "config",
                    f"Comprobación {index} incompatible con la ejecución aislada.",
                )
                break
            code, err = await command(argv, root, 115)
            if code:
                names = re.findall(r"FAILED ([\w./:-]{1,140})", err)[:4]
                problem("tests", f"Comprobación {index} fallida. " + ", ".join(names))
                break
            checked.append("Prueba " + str(index) + ((" · " + line) if auto else ""))

    def functional_gate(line):
        args = shlex.split(line)
        return bool(args) and (
            args[0].endswith("pytest")
            or (args[0] == "node" and "--test" in args)
            or args[1:3] in (["-m", "pytest"], ["-m", "unittest"])
        )

    functional = not issues and any(functional_gate(line) for line in gates or auto)
    unsupported = sorted(
        {
            Path(n).suffix.lower() or "sin extensión"
            for n in changes
            if Path(n).suffix.lower()
            not in {
                ".py",
                ".js",
                ".mjs",
                ".cjs",
                ".ts",
                ".tsx",
                ".jsx",
                ".mts",
                ".cts",
                ".qml",
                ".json",
                ".html",
                ".htm",
                ".css",
            }
        }
    )
    level = (
        "fallida"
        if issues
        else "pruebas"
        if functional
        else "parcial"
        if checked
        else "sin verificar"
    )
    return {
        "ok": not issues,
        "visual": frames,
        "level": level,
        "uncovered": unsupported[:12],
        "checked": list(dict.fromkeys(checked))[:14],
        "issues": issues,
        "categories": sorted(kinds),
    }
