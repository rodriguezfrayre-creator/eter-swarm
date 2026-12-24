"""2026 Cognitive Engine for UNIT-06 · Fairy Local.

Implements lightweight, VRAM-friendly versions of proven small-LLM scaling patterns:
- AutoThink / AdaMEM adaptive mode routing (fast / reflect / deep)
- OptiLLM-style Draft -> Critic -> Refine reflection loop
- TTD-DR / local-deep-research multi-query search + full-page reading + gap round
- SmallCode / smolagents compound read-only repo inspector (strict token budget)
- rStar AST-safe Python math verifier (zero eval risk)
- A-MEM / Mem0 self-consolidating knowledge merging + Zettelkasten cross-links
"""
from __future__ import annotations

import ast
import math
import operator
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import ollama_ops
import web_ops

# --- Slash command & mode classification (AdaMEM / AutoThink) ---

REFLECT_TRIGGERS = (
    "arquitectura",
    "debug",
    "depura",
    "error",
    "bug",
    "falla",
    "optimiza",
    "refactor",
    "explica paso a paso",
    "por que",
    "por qué",
    "como implementar",
    "cómo implementar",
    "compara",
    "ventajas",
    "desventajas",
    "algoritmo",
    "codigo",
    "código",
    "funcion",
    "función",
    "calcula",
    "demuestra",
    "revisa",
    "audita",
)

DEEP_TRIGGERS = (
    "investiga",
    "deep research",
    "a fondo",
    "en profundidad",
    "novedades",
    "noticias",
    "actualidad",
    "ultima version",
    "última versión",
    "lo nuevo",
    "estado del arte",
    "benchmark",
    "benchmarks",
    "release",
    "changelog",
    "2026",
    "2027",
)

REPO_TRIGGERS = (
    "este proyecto",
    "este repo",
    "mi repo",
    "mi codigo",
    "mi código",
    "archivo",
    "archivos",
    "modulo",
    "módulo",
    "funcion",
    "función",
    "endpoint",
    "server.py",
    "app.js",
    "styles.css",
    "index.html",
    "db.py",
    "git status",
    "en el proyecto",
    "del proyecto",
)

FILE_MENTION_RE = re.compile(r"\b([A-Za-z0-9_./-]+\.(?:py|js|ts|tsx|css|html|qml|md|json|toml|sh|rs|go))\b")
MATH_EXPR_RE = re.compile(r"(?<![A-Za-z0-9_.])(\(?-?\d+(?:\.\d+)?(?:\s*[\+\-\*/\^%]\s*\(?-?\d+(?:\.\d+)?\)?)+)(?![A-Za-z0-9_.])")


def parse_cognitive_command(raw_message: str) -> tuple[str, str]:
    """Return (cmd, body) for /deep, /reflect, /rapido, /repo, /calc, /regla, /web, /aprender."""
    msg = (raw_message or "").strip()
    low = msg.lower()
    for prefix, cmd in (
        ("/deep ", "deep"),
        ("/investigar ", "deep"),
        ("/reflect ", "reflect"),
        ("/pensar ", "reflect"),
        ("/rapido ", "fast"),
        ("/rápido ", "fast"),
        ("/fast ", "fast"),
        ("/repo ", "repo"),
        ("/calc ", "calc"),
        ("/regla ", "rule"),
        ("/web ", "web"),
        ("/aprender ", "learn"),
        ("/learn ", "learn"),
    ):
        if low.startswith(prefix):
            return cmd, msg[len(prefix):].strip()
    return "", msg


def resolve_cognitive_mode(prompt: str, requested_mode: str = "auto", web_mode: str = "auto") -> str:
    """Resolve effective cognitive mode: 'fast' | 'reflect' | 'deep'."""
    cmd, body = parse_cognitive_command(prompt)
    if cmd in ("deep", "learn"):
        return "deep"
    if cmd in ("reflect", "repo"):
        return "reflect"
    if cmd in ("fast", "calc"):
        return "fast"

    req = (requested_mode or "auto").lower()
    if req in ("fast", "reflect", "deep"):
        return req

    # Auto-adaptive routing (AdaMEM / AutoThink)
    norm = web_ops._strip_accents(body).lower()
    if web_mode != "off" and (
        cmd == "web"
        or web_ops.extract_urls(body)
        or any(k in norm for k in DEEP_TRIGGERS)
    ):
        return "deep"
    if (
        FILE_MENTION_RE.search(body)
        or any(k in norm for k in REFLECT_TRIGGERS)
        or (len(body) > 120 and "?" in body)
    ):
        return "reflect"
    return "fast"


# --- rStar AST-Safe Python Math Verifier ---

_SAFE_BINOPS: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_SAFE_UNARYOPS: dict[type, Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_SAFE_FUNCS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "ceil": math.ceil,
    "floor": math.floor,
    "pow": pow,
}
_SAFE_CONSTS: dict[str, float] = {"pi": math.pi, "e": math.e}


def _eval_ast_node(node: ast.AST) -> float | int:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id in _SAFE_CONSTS:
        return _SAFE_CONSTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARYOPS:
        return _SAFE_UNARYOPS[type(node.op)](_eval_ast_node(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BINOPS:
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("Exponente demasiado grande")
        return _SAFE_BINOPS[type(node.op)](left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
        args = [_eval_ast_node(a) for a in node.args]
        return _SAFE_FUNCS[node.func.id](*args)
    raise ValueError("Expresión no permitida")


def verify_safe_math(prompt: str) -> list[dict[str, str]]:
    """Safely evaluate explicit /calc or inline arithmetic expressions via AST whitelist."""
    cmd, body = parse_cognitive_command(prompt)
    candidates: list[str] = []
    if cmd == "calc" and body:
        candidates.append(body.replace("^", "**"))
    else:
        for m in MATH_EXPR_RE.finditer(body):
            expr = m.group(1).strip()
            # Skip date-like strings such as 2026-12-13 or version ranges
            if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", expr):
                continue
            candidates.append(expr.replace("^", "**"))

    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for expr in candidates[:3]:
        if expr in seen:
            continue
        seen.add(expr)
        try:
            tree = ast.parse(expr, mode="eval")
            val = _eval_ast_node(tree)
            if isinstance(val, float):
                val_str = f"{val:.6f}".rstrip("0").rstrip(".")
            else:
                val_str = str(val)
            results.append({"expr": expr, "result": val_str})
        except (SyntaxError, ArithmeticError, TypeError, ValueError, RecursionError):
            continue
    return results


# --- SmallCode / smolagents Compound Read-Only Repo Inspector ---

def should_inspect_repo(prompt: str) -> bool:
    cmd, body = parse_cognitive_command(prompt)
    if cmd == "repo":
        return True
    if FILE_MENTION_RE.search(body):
        return True
    norm = web_ops._strip_accents(body).lower()
    return any(t in norm for t in REPO_TRIGGERS)


def inspect_repo_context(cwd: str, prompt: str, max_chars: int = 2300) -> dict[str, Any]:
    """Compound read-only repo tool (git status + tree + targeted file slices + rg hits)."""
    root = Path(cwd).expanduser()
    if not root.exists() or not root.is_dir():
        return {"used": False, "summary": "", "files_read": []}

    parts: list[str] = [f"[HERRAMIENTA REPO LOCAL (solo lectura) · {root}]"]
    files_read: list[str] = []

    # 1. Compact file listing (top 2 levels, excluding heavy dirs)
    ignore = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}
    listed: list[str] = []
    try:
        for p in sorted(root.iterdir()):
            if p.name in ignore or p.name.startswith("."):
                continue
            if p.is_dir():
                sub = [c.name for c in sorted(p.iterdir()) if c.name not in ignore][:8]
                listed.append(f"{p.name}/ ({', '.join(sub)})" if sub else f"{p.name}/")
            else:
                listed.append(p.name)
            if len(listed) >= 22:
                break
    except OSError:
        pass
    if listed:
        parts.append("Estructura: " + ", ".join(listed))

    # 2. Git short status (fast)
    if (root / ".git").exists():
        try:
            st = subprocess.run(
                ["git", "-C", str(root), "status", "--short"], check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
            if st.returncode == 0 and st.stdout.strip():
                parts.append("Git status:\n" + "\n".join(st.stdout.strip().splitlines()[:8]))
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass

    # 3. Read explicitly mentioned files (strictly bounded)
    mentioned = FILE_MENTION_RE.findall(prompt)
    for rel in mentioned[:2]:
        candidates = [root / rel, root / "static" / rel, root / "tests" / rel]
        target = next((c for c in candidates if c.is_file()), None)
        if not target:
            continue
        try:
            resolved = target.resolve()
            if not str(resolved).startswith(str(root.resolve())):
                continue
            txt = resolved.read_text(encoding="utf-8", errors="replace")[:900]
            rel_label = str(resolved.relative_to(root.resolve()))
            files_read.append(rel_label)
            parts.append(f"Extracto de `{rel_label}`:\n```\n{txt}\n```")
        except OSError:
            continue

    # 4. Targeted ripgrep search for top keywords
    rg_bin = shutil.which("rg")
    tokens = sorted(web_ops._tokenize(prompt), key=len, reverse=True)
    search_terms = [t for t in tokens if len(t) >= 4][:2]
    if rg_bin and search_terms:
        hits: list[str] = []
        for term in search_terms:
            try:
                proc = subprocess.run(
                    [
                        rg_bin,
                        "-n",
                        "--max-count", "2",
                        "--max-filesize", "200K",
                        "--glob", "!.venv/*",
                        "--glob", "!node_modules/*",
                        "--fixed-strings",
                        term,
                        str(root),
                    ], check=False,
                    capture_output=True,
                    text=True,
                    timeout=3,
                )
                for ln in (proc.stdout or "").splitlines()[:4]:
                    short_ln = ln.replace(str(root) + "/", "")[:150]
                    hits.append(short_ln)
            except (OSError, subprocess.SubprocessError, UnicodeError):
                continue
        if hits:
            parts.append("Coincidencias en código:\n" + "\n".join(hits[:6]))

    summary = "\n\n".join(parts)[:max_chars]
    return {"used": len(parts) > 1, "summary": summary, "files_read": files_read}


# --- TTD-DR / local-deep-research Multi-Query & Full-Page Reader ---

def plan_research_queries(query: str, model: str) -> list[str]:
    """Ask Fairy to decompose a complex query into 2-3 sharp search queries (fast fallback)."""
    base = web_ops._clean_search_query(query)
    if not base:
        return []
    queries = [base]
    try:
        chunks: list[str] = []
        for piece, _ in ollama_ops.stream_ollama_chat(
            model=model,
            prompt=(
                f"Genera exactamente 2 búsquedas web complementarias y breves (máximo 7 palabras cada una, "
                f"una por línea, sin numeración ni explicaciones) para investigar a fondo: {base}"
            ),
            system_prompt="Eres un planificador de búsqueda web. Devuelve SOLO 2 líneas cortas.",
            num_ctx=4096,
            think=False,
        ):
            if piece:
                chunks.append(piece)
        raw = "".join(chunks).strip()
        for ln in raw.splitlines():
            clean = re.sub(r"^[\-\*\d.)\s]+", "", ln).strip().strip('"').strip("'")
            if 4 <= len(clean) <= 95 and clean.lower() not in {q.lower() for q in queries}:
                queries.append(clean)
            if len(queries) >= 3:
                break
    except (OSError, ValueError, RuntimeError, TypeError):
        pass
    return queries[:3]


def run_deep_research(
    prompt: str,
    model: str,
    on_progress: Callable[[str], None] | None = None,
    max_pages: int = 2,
) -> dict[str, Any]:
    """Multi-step web research: decompose -> multi-search -> full-page read -> gap round."""
    def _emit(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    clean_q = web_ops._clean_search_query(prompt)
    urls_in_prompt = web_ops.extract_urls(prompt, limit=2)
    sources: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    def _add(src: dict[str, str]) -> None:
        u = src.get("url") or ""
        if not u or u in seen_urls:
            return
        seen_urls.add(u)
        sources.append(src)

    for u in urls_in_prompt:
        _emit(f"Deep Research · Leyendo URL directa: {u[:70]}...")
        fetched = web_ops.fetch_url_text(u, max_chars=2200)
        if fetched:
            _add(fetched)

    _emit(f"Deep Research 1/3 · Planificando sub-consultas para «{clean_q[:70]}»...")
    sub_queries = plan_research_queries(clean_q, model=model) or ([clean_q] if clean_q else [])

    _emit(f"Deep Research 2/3 · Buscando en {len(sub_queries)} ángulo(s): {' · '.join(sub_queries[:3])[:110]}")
    for sq in sub_queries:
        for item in web_ops.search_web(sq, max_results=3):
            _add(item)

    # Gap round if results are sparse
    if len(sources) < 3 and clean_q:
        _emit("Deep Research 2.5/3 · Ronda de refuerzo (gap check)...")
        for item in web_ops.search_web(f"{clean_q} documentation guide", max_results=3):
            _add(item)

    # Full-page reading of top 2 authoritative non-video pages
    pages_read = 0
    for src in sources:
        if pages_read >= max_pages:
            break
        u = src.get("url") or ""
        if src.get("source") == "url-fetch" or any(skip in u.lower() for skip in ("youtube.com", "youtu.be", "tiktok.com", "instagram.com")):
            continue
        _emit(f"Deep Research 3/3 · Leyendo contenido completo de {src.get('title', u)[:64]}...")
        fetched = web_ops.fetch_url_text(u, max_chars=1500)
        if fetched and len(fetched.get("snippet", "")) > len(src.get("snippet", "")):
            src["snippet"] = fetched["snippet"][:1100]
            src["source"] = f"{src.get('source', 'web')}+full"
            pages_read += 1

    return {
        "queries": sub_queries,
        "pages_read": pages_read,
        "sources": sources[:6],
    }


# --- A-MEM / Mem0 Knowledge Consolidation & Zettelkasten Links ---

def find_similar_knowledge_entry(
    entries: list[dict[str, Any]],
    topic: str,
    threshold: float = 0.45,
) -> dict[str, Any] | None:
    """Find an existing knowledge entry covering the same topic so we update instead of duplicate."""
    t_norm = web_ops._strip_accents(topic).lower().strip()
    t_tokens = web_ops._tokenize(topic)
    if not t_norm:
        return None

    best_score = 0.0
    best_item: dict[str, Any] | None = None
    for item in entries:
        e_norm = web_ops._strip_accents(item.get("topic") or "").lower().strip()
        if not e_norm:
            continue
        if t_norm == e_norm or (len(t_norm) >= 12 and (t_norm in e_norm or e_norm in t_norm)):
            return item
        e_tokens = web_ops._tokenize(item.get("topic") or "")
        if not t_tokens or not e_tokens:
            continue
        inter = len(t_tokens & e_tokens)
        union = len(t_tokens | e_tokens)
        jaccard = inter / union if union else 0.0
        if jaccard > best_score:
            best_score = jaccard
            best_item = item

    return best_item if best_score >= threshold else None


def compute_knowledge_links(
    entries: list[dict[str, Any]],
    topic: str,
    summary: str,
    exclude_id: str = "",
    limit: int = 3,
) -> list[str]:
    """Compute Zettelkasten-style related topic links (A-MEM pattern)."""
    q_tokens = web_ops._tokenize(f"{topic} {summary[:400]}")
    if not q_tokens:
        return []
    scored: list[tuple[int, str]] = []
    for item in entries:
        if item.get("id") == exclude_id:
            continue
        e_tokens = web_ops._tokenize(f"{item.get('topic', '')} {item.get('tags', '')} {(item.get('summary') or '')[:300]}")
        overlap = len(q_tokens & e_tokens)
        if overlap >= 2:
            scored.append((overlap, item.get("topic") or item.get("id") or ""))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [t for _, t in scored[:limit]]


def merge_sources(old_sources: list[dict[str, str]], new_sources: list[dict[str, str]], limit: int = 6) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for src in (new_sources or []) + (old_sources or []):
        u = (src.get("url") or "").strip()
        if not u or u in seen:
            continue
        seen.add(u)
        out.append(src)
        if len(out) >= limit:
            break
    return out
