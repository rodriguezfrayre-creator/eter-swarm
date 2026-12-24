"""Review immutable skill packages and provision project-private dependencies."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import db

MAX_FILES = 900
MAX_SIZE = 24 * 1024 * 1024
SKIP = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".DS_Store",
}
PRIVATE = {
    ".gitconfig",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".env",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "auth.json",
}
SCRIPT = {".py", ".js", ".cjs", ".mjs", ".sh", ".bash", ".ts", ".rb", ".ps1", ".pl"}
TOOLS = Path.home() / ".local/share/eter-swarm-tools/node_modules/.bin"


def _path(name):
    parts = name.split("/")
    if (
        any(
            s in ("", ".", "..")
            or len(s) > 180
            or "\\" in s
            or any(ord(c) < 32 for c in s)
            for s in parts
        )
        or len(name) > 512
    ):
        raise ValueError("Ruta no permitida en la skill.")
    if any(p in SKIP for p in parts) or name.endswith((".pyc", ".pyo")):
        return False
    if any(
        p.lower() in PRIVATE or p.lower().startswith(".env.") and p != ".env.example"
        for p in parts
    ) or name.endswith((".key", ".p12", ".pem")):
        raise ValueError(
            "La carpeta contiene credenciales o configuración privada. Retíralas antes de importar."
        )
    return True


def collect(url, local_dir, read):
    files = {}
    size = 0

    def add(name, n, load):
        nonlocal size
        if not _path(name):
            return
        size += n
        if n > MAX_SIZE or size > MAX_SIZE or len(files) >= MAX_FILES:
            raise ValueError("El paquete supera los 24 MB o 900 archivos.")
        if name in files:
            raise ValueError("El paquete contiene nombres duplicados.")
        data = load()
        if len(data) != n:
            raise ValueError("El archivo cambió al preparar la vista previa.")
        files[name] = data

    if url:
        org, repo, ref, *parts = urlsplit(url).path.strip("/").split("/")
        prefix = "/".join(parts[:-1])
        if prefix:
            prefix += "/"
        data = read(
            f"https://codeload.github.com/{org}/{repo}/zip/{ref}", 64 * 1024 * 1024, 30
        )
        with zipfile.ZipFile(io.BytesIO(data)) as arc:
            for item in arc.infolist():
                path = item.filename.partition("/")[2]
                if item.is_dir() or not path.startswith(prefix):
                    continue
                if stat.S_ISLNK(item.external_attr >> 16):
                    raise ValueError("La skill contiene un enlace simbólico.")
                add(
                    path[len(prefix) :],
                    item.file_size,
                    lambda item=item: arc.read(item),
                )
    else:
        for folder, dirs, names in os.walk(local_dir):
            dirs[:] = [d for d in dirs if d not in SKIP]
            for name in dirs + names:
                p = Path(folder) / name
                if p.is_symlink():
                    raise ValueError("La skill contiene un enlace simbólico.")
            for name in names:
                p = Path(folder) / name
                if not p.is_file():
                    raise ValueError("Solo se admiten archivos normales.")
                add(p.relative_to(local_dir).as_posix(), p.stat().st_size, p.read_bytes)
    if "SKILL.md" not in files or len(files["SKILL.md"]) > 64000:
        raise ValueError("No se encontró SKILL.md de hasta 64 KB en esa carpeta.")
    return files


def _run(args, cwd):
    env = {
        "PATH": f"{TOOLS}:/usr/bin:/bin",
        "HOME": str(cwd),
        "LANG": "C.UTF-8",
        "UV_NO_CONFIG": "1",
        "UV_PYTHON_DOWNLOADS": "never",
        "UV_NO_CACHE": "1",
        "UV_HTTP_TIMEOUT": "18",
        "npm_config_ignore_scripts": "true",
        "npm_config_audit": "false",
        "npm_config_fund": "false",
        "npm_config_registry": "https://registry.npmjs.org/",
        "npm_config_fetch_retries": "1",
        "npm_config_userconfig": "/dev/null",
    }
    try:
        subprocess.run(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=80,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            f"No se pudo completar {args[0]}. Revisa la conexión y las versiones de las dependencias."
        ) from exc


def _dependencies(files, tmp):
    locks = {}
    deps = []
    raw = "\n".join(
        files[key].decode("utf-8-sig")
        for key in ("requirements.txt", "scripts/requirements.txt")
        if key in files
    )
    reqs = [line.split("#")[0].strip() for line in raw.splitlines()]
    if "pyproject.toml" in files:
        config = tomllib.loads(files["pyproject.toml"].decode())
        reqs.extend(config.get("project", {}).get("dependencies", []))
    reqs = [r for r in reqs if r]
    if reqs:
        if len(reqs) > 160 or any(
            not isinstance(r, str)
            or not re.fullmatch(
                r"""[a-zA-Z0-9][a-zA-Z0-9_.,;=><!~*+\[\] '"()-]{0,399}""", r
            )
            for r in reqs
        ):
            raise ValueError(
                "Usa dependencias de PyPI sin rutas, opciones de pip ni URL externas."
            )
        (tmp / "requirements.in").write_text("\n".join(reqs) + "\n")
        _run(
            [
                "uv",
                "pip",
                "compile",
                "--no-build",
                "--no-header",
                "--no-annotate",
                "--generate-hashes",
                "--python",
                sys.executable,
                "requirements.in",
                "-o",
                "requirements.lock",
            ],
            tmp,
        )
        lock = (tmp / "requirements.lock").read_text()
        if lock.strip():
            locks["python"] = lock
            deps.extend(
                "PyPI · " + line.rstrip(" " + chr(92))
                for line in lock.splitlines()
                if line and not line.startswith((" ", "#"))
            )
    if "package.json" in files or "scripts/package.json" in files:
        direct = {}
        for filename in ("package.json", "scripts/package.json"):
            if filename not in files:
                continue
            requirements = json.loads(files[filename]).get("dependencies", {})
            if not isinstance(requirements, dict):
                raise TypeError("Lista de dependencias de npm inválida.")
            if any(
                name in direct and direct[name] != spec
                for name, spec in requirements.items()
            ):
                raise ValueError(
                    "Versiones incompatibles entre los manifiestos de npm."
                )
            direct.update(requirements)
        if not isinstance(direct, dict) or len(direct) > 160:
            raise ValueError("Manifest de npm inválido.")
        if direct:
            for key, spec in direct.items():
                if (
                    not re.fullmatch(r"(?:@[a-z0-9_.-]+/)?[a-z0-9][a-z0-9_.-]*", key)
                    or not isinstance(spec, str)
                    or not re.fullmatch(r"[a-zA-Z0-9. ~^=|<>*+-]{1,128}", spec)
                ):
                    raise ValueError(
                        "Solo se admiten dependencias del registro público de npm."
                    )
            manifest = json.dumps(
                {
                    "name": "swarm-skill",
                    "version": "1.0.0",
                    "private": True,
                    "dependencies": direct,
                },
                sort_keys=True,
            )
            (tmp / "package.json").write_text(manifest)
            _run(
                [
                    "npm",
                    "install",
                    "--ignore-scripts",
                    "--package-lock-only",
                    "--omit=dev",
                ],
                tmp,
            )
            lock = (tmp / "package-lock.json").read_text()
            packages = json.loads(lock)["packages"]
            if len(packages) > 1100:
                raise ValueError("El árbol de npm es demasiado grande.")
            for name, item in packages.items():
                if not name:
                    continue
                parsed = urlsplit(item.get("resolved", ""))
                if (
                    parsed.scheme != "https"
                    or parsed.netloc != "registry.npmjs.org"
                    or not item.get("integrity", "").startswith(("sha512-", "sha256-"))
                    or item.get("link")
                ):
                    raise ValueError(
                        "El paquete contiene una dependencia de npm sin integridad verificable."
                    )
                deps.append(
                    "npm · " + name.split("node_modules/")[-1] + "@" + item["version"]
                )
            locks.update(npm=lock, manifest=manifest)
    return locks, deps


def prepare(pid, source, url, local_dir, read, expected):
    try:
        files = collect(url, local_dir, read)
        text = files["SKILL.md"].decode("utf-8-sig")
        if not text.strip() or hashlib.sha256(text.encode()).hexdigest() != expected:
            raise ValueError("SKILL.md cambió. Vuelve a revisar la guía.")
        with tempfile.TemporaryDirectory(prefix="swarm-lock-") as tmp:
            locks, deps = _dependencies(files, Path(tmp))
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as arc:
            for name in sorted(files):
                arc.writestr(
                    zipfile.ZipInfo("skill/" + name),
                    files[name],
                    compress_type=zipfile.ZIP_DEFLATED,
                )
            arc.writestr(
                zipfile.ZipInfo("lock.json"), json.dumps([locks, deps], sort_keys=True)
            )
    except (
        OSError,
        zipfile.BadZipFile,
        UnicodeError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
    ) as exc:
        raise ValueError(
            "No se pudo preparar la carpeta completa. Comprueba sus archivos y manifiestos."
        ) from exc
    blob = data.getvalue()
    fingerprint = hashlib.sha256(blob).hexdigest()
    with db._conn() as con:
        con.execute(
            "INSERT OR REPLACE INTO studio_packages VALUES(?,?,?,?,?)",
            (pid, source, fingerprint, blob, time.time()),
        )
        con.execute(
            """DELETE FROM studio_packages WHERE rowid IN (
             SELECT p.rowid FROM studio_packages p LEFT JOIN studio_guides g USING(pid,source,digest)
             WHERE p.pid=? AND g.pid IS NULL ORDER BY p.stamp DESC LIMIT -1 OFFSET 12)""",
            (pid,),
        )
    return fingerprint


def load(pid, source, fingerprint):
    with db._conn() as con:
        row = con.execute(
            "SELECT blob FROM studio_packages WHERE pid=? AND source=? AND digest=?",
            (pid, source, fingerprint),
        ).fetchone()
    if not row:
        return None
    if hashlib.sha256(row[0]).hexdigest() != fingerprint:
        raise ValueError("El paquete no coincide con la versión revisada.")
    with zipfile.ZipFile(io.BytesIO(row[0])) as arc:
        locks, deps = json.loads(arc.read("lock.json"))
        files = {n[6:]: arc.read(n) for n in arc.namelist() if n.startswith("skill/")}
    return files, locks, deps


def summary(bundle):
    files, locks, deps = bundle
    scripts = [
        n for n in files if Path(n).suffix.lower() in SCRIPT or n.startswith("scripts/")
    ]
    return {
        "files": list(files),
        "scripts": scripts,
        "size": sum(map(len, files.values())),
        "dependencies": deps,
        "network": bool(locks),
    }


def base(pid, db_path=None):
    return (
        (db_path or db.DB_PATH).parent
        / "studio-skills"
        / hashlib.sha256(pid.encode()).hexdigest()
    )


def discard(pid, folder):
    if folder and re.fullmatch("[a-f0-9]{32}", folder):
        shutil.rmtree(base(pid) / folder, ignore_errors=True)


def provision(pid, folder, bundle):
    files, locks, _ = bundle
    root = base(pid) / folder
    root.mkdir(mode=0o700, parents=True)
    try:
        with tempfile.TemporaryDirectory(prefix="swarm-deps-") as tmp:
            tmp = Path(tmp)
            if "python" in locks:
                (tmp / "requirements.lock").write_text(locks["python"])
                _run(
                    [
                        "uv",
                        "venv",
                        "--no-project",
                        "--python",
                        sys.executable,
                        str(root / "venv"),
                    ],
                    tmp,
                )
                _run(
                    [
                        "uv",
                        "pip",
                        "install",
                        "--python",
                        str(root / "venv/bin/python"),
                        "--require-hashes",
                        "--only-binary",
                        ":all:",
                        "-r",
                        "requirements.lock",
                    ],
                    tmp,
                )
            if "npm" in locks:
                (tmp / "package.json").write_text(locks["manifest"])
                (tmp / "package-lock.json").write_text(locks["npm"])
                _run(["npm", "ci", "--ignore-scripts", "--omit=dev"], tmp)
                shutil.move(tmp / "node_modules", root / "node_modules")
        for name, data in files.items():
            if not _path(name):
                raise ValueError("Archivo inválido.")
            dest = root / "skill" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            dest.chmod(0o700 if data.startswith(b"#!") else 0o600)
    except BaseException:
        discard(pid, folder)
        raise
