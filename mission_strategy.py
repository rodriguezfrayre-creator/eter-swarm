"""Cheap preflight, bounded project map and deterministic scheduling policies."""

import os
import re
import stat
from collections import Counter
from pathlib import Path

from mission_workspace import _DIR, MAX_FILE_BYTES, MAX_TREE_BYTES, _excluded

PATHS = re.compile(r"(?<![\w./-])(?:[\w.-]+/)*[\w-]+\.[A-Za-z0-9]{1,10}\b")
DESIGN = re.compile(
    r"\b(?:diseñ[oa]|ui|ux|css|interfaz|maqueta|estética|tipografía|landing|visual|rediseñ\w*)\b",
    re.IGNORECASE,
)
RISK = re.compile(
    r"\b(?:admin\w*|elimina\w*|borr\w*|migr\w*|seguridad|producción|desplieg\w*|permisos|sudo|auth\w*|refactor\w*|arquitectura|audita\w*|paralel\w*|integral|base de datos|pagos|instala\w*)\b",
    re.IGNORECASE,
)
BUDGET = {"Flash": 30000, "Normal": 110000, "Deep Swarm": 240000}
SOURCE = {
    "src",
    "lib",
    "tests",
    "test",
    "app",
    "public",
    "static",
    "components",
    "scripts",
    "tools",
    "qml",
    "modules",
    "assets",
}
CODE = {
    ".py",
    ".js",
    ".ts",
    ".jsx",
    ".tsx",
    ".qml",
    ".json",
    ".html",
    ".css",
    ".md",
    ".toml",
    ".mjs",
    ".cjs",
    ".sh",
    ".yaml",
    ".yml",
    ".rs",
    ".go",
    ".vue",
    ".svelte",
    ".txt",
}


def category(text):
    if DESIGN.search(text):
        return "visual"
    if RISK.search(text):
        return "arquitectura"
    if re.search(
        r"\b(?:readme|documenta\w*|ortografía|resume|traduce)\b", text, re.IGNORECASE
    ):
        return "documentación"
    if re.search(r"\b(?:test\w*|prueba\w*|pytest|verifica\w*)\b", text, re.IGNORECASE):
        return "pruebas"
    return "código"


def mode(text, restricted=False):
    if (
        restricted
        or len(text) > 550
        or RISK.search(text)
        or len(set(PATHS.findall(text))) > 2
    ):
        return "Deep Swarm"
    if (
        re.fullmatch(
            r"(?:corrige (?:la ortografía|un typo|las erratas) (?:de|en)|resume|traduce al (?:español|inglés)) [\w/-]+\.(?:md|txt)\.?",
            text.strip(),
            re.IGNORECASE,
        )
        and ".." not in text
        and not re.search(r"\s/", text)
    ):
        return "Flash"
    if DESIGN.search(text) or re.search(
        r"\b(?:corrige|añade|agrega|crea|implementa|modifica|actualiza|revisa|analiza|arregla|genera|explica|cambia|escribe|resume|traduce)\b",
        text,
        re.IGNORECASE,
    ):
        return "Normal"
    return "Deep Swarm"


def files(text):
    return {x.casefold() for x in PATHS.findall(text) if ".." not in x}


def collision(task, others, write):
    if not write or "solo lectura" in task["role"]:
        return False
    for other in others:
        if "solo lectura" in other["role"]:
            continue
        a, b = files(task["instruction"]), files(other["instruction"])
        if {Path(p).name for p in a} & {Path(p).name for p in b}:
            return True
        if (not a or not b) and re.search(
            r"\b(?:modifica|edita|actualiza|crea|cambia|corrige|implementa)\w*",
            task["instruction"] + " " + other["instruction"],
            re.IGNORECASE,
        ):
            return True
    return False


def inspect(root, text):
    """Metadata only. Never follow links or read a file during preflight."""
    entries = []
    visited = 0
    ignored = 0
    wanted = files(text)

    def walk(fd, prefix):
        nonlocal visited, ignored
        if len(prefix) > 48:
            raise RuntimeError("Proyecto muy profundo. Selecciona una subcarpeta.")
        with os.scandir(fd) as nodes:
            for node in nodes:
                visited += 1
                if visited > 160000:
                    raise RuntimeError(
                        "Más de 160 000 entradas. Selecciona una subcarpeta para esta misión."
                    )
                name = node.name
                if _excluded(name) or name.startswith(".mission-workspace-"):
                    continue
                try:
                    st = node.stat(follow_symlinks=False)
                except FileNotFoundError:
                    continue
                path = (*prefix, name)
                if stat.S_ISDIR(st.st_mode):
                    sub = os.open(name, _DIR, dir_fd=fd)
                    try:
                        walk(sub, path)
                    finally:
                        os.close(sub)
                elif stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
                    if st.st_size > MAX_FILE_BYTES:
                        if (
                            "/".join(path).casefold() in wanted
                            or name.casefold() in wanted
                        ):
                            raise RuntimeError(
                                "Un archivo solicitado supera 8 MiB. Prepara una muestra o un archivo más pequeño."
                            )
                        ignored += 1
                    else:
                        entries.append(("/".join(path), st.st_size))

    try:
        fd = os.open(root, _DIR)
        try:
            walk(fd, ())
        finally:
            os.close(fd)
    except OSError as e:
        raise RuntimeError(
            "No pude inspeccionar la carpeta. Revisa su ruta y permisos antes de planificar."
        ) from e
    total = sum(s for _, s in entries)
    scope = []
    count = len(entries)
    if total > MAX_TREE_BYTES or count > 12000:
        # No guessed partial data sets. Select source trees, manifests and named inputs.
        explicit = {x.strip("./") for x in re.findall(r"[\w./-]+", text) if "/" in x}
        if len(explicit) > 100:
            raise RuntimeError("Acota la selección a menos de cien rutas.")
        common = {
            ".py",
            ".ts",
            ".tsx",
            ".jsx",
            ".qml",
            ".js",
            ".css",
            ".mjs",
            ".go",
            ".rs",
            ".sh",
            ".vue",
            ".svelte",
        }
        # Include nested code outside conventional src/ trees and its local manifests.
        # Generated reports, dumps and media stay out unless explicitly requested.
        parents = {
            p.rpartition("/")[0] for p, _ in entries if Path(p).suffix.lower() in common
        }
        linked = {
            "package.json",
            "tsconfig.json",
            "pyproject.toml",
            "index.html",
            "requirements.txt",
            "pytest.ini",
            "Cargo.toml",
            "go.mod",
            "qmldir",
        }

        def keep(p):
            head = p.partition("/")[0]
            return (
                Path(p).suffix.lower() in common
                or (p.rpartition("/")[0] in parents and Path(p).name in linked)
                or p.casefold() in wanted
                or p.split("/")[-1].casefold() in wanted
                or any(p.startswith(x + "/") for x in explicit if x and ".." not in x)
                or (Path(p).suffix.lower() in CODE and ("/" not in p or head in SOURCE))
            )

        entries = [(p, s) for p, s in entries if keep(p)]
        if (
            not entries
            or sum(s for _, s in entries) > MAX_TREE_BYTES
            or len(entries) > 12000
        ):
            raise RuntimeError(
                "La copia supera el límite de 128 MiB o 12 000 archivos. Selecciona una subcarpeta o separa los datos antes de planificar."
            )
        scope = sorted(p for p, _ in entries)
    sizes = Counter(Path(p).suffix.lower() for p, _ in entries)
    extensions = {k: v for k, v in sizes.most_common(20) if k in CODE}
    return {
        "scope": scope,
        "inventory": {
            "files": len(entries),
            "bytes": sum(s for _, s in entries),
            "omitted": ignored + count - len(entries),
            "extensions": extensions,
            "roots": sorted(
                {
                    p.split("/")[0]
                    for p, _ in entries
                    if "/" in p and p.split("/")[0] in SOURCE
                }
            ),
        },
    }


def index(root, instruction, limit=14):
    """Rank names only. Cached per approved staged tree, no source in the prompt."""
    terms = {s.casefold() for s in re.findall(r"[\w-]{4,}", instruction)}
    paths = files(instruction)

    def score(p):
        return (
            p.lower() in paths or Path(p).name.lower() in paths,
            len(set(re.findall(r"[\w-]+", p.lower())) & terms),
            -len(p),
        )

    return sorted(
        (p for p in root if score(p)[:2] != (False, 0)), key=score, reverse=True
    )[:limit]


def excerpt(value, limit):
    if not isinstance(value, str) or len(value) <= limit:
        return value
    return (
        value[: limit * 2 // 3]
        + "\n[… extracto, consulta la fuente si falta información …]\n"
        + value[-limit // 3 :]
    )


def summary_data(results):
    limit = max(1600, 18000 // max(1, len(results)))
    return {
        k: dict(v, output=excerpt(v.get("output"), limit)) for k, v in results.items()
    }


def local_summary(results):
    return "\n\n".join(
        f"**{k}** · {r['summary']}\n{r.get('output') or ''}" for k, r in results.items()
    )
