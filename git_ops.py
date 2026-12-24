"""Safe Git worktree, full-diff (incl. untracked & commits), conflict check, and apply helpers."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

WORKTREES_DIR = Path("/tmp/eter-swarm-worktrees")


def git_repo_root(cwd: str) -> Path | None:
    try:
        res = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"], check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def primary_worktree(path: Path) -> Path | None:
    """Git lists the main checkout first, even when called from a linked one."""
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "worktree", "list", "--porcelain", "-z"],
            capture_output=True, text=True, check=True, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    first = result.stdout.partition("\0")[0]
    return Path(first.removeprefix("worktree ")) if first.startswith("worktree ") else None


def git_head_sha(repo: Path) -> str | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"], check=False,
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def create_worktree(repo: Path, slot_id: int, run_id: str) -> tuple[Path, str, str]:
    WORKTREES_DIR.mkdir(parents=True, exist_ok=True)
    base_sha = git_head_sha(repo) or "HEAD"
    branch = f"swarm/slot-{slot_id}-{run_id[:6]}"
    wt_path = WORKTREES_DIR / f"slot-{slot_id}-{run_id[:6]}"
    if wt_path.exists() or wt_path.is_symlink():
        raise RuntimeError("Ya existe el directorio del worktree. Se conservó sin cambios.")
    res = subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-b", branch, str(wt_path), base_sha], check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git worktree add falló: {res.stderr.strip()}")
    return wt_path, branch, base_sha


def get_full_diff(target: Path, base_sha: str | None = None) -> dict[str, Any]:
    """
    Compute complete diff including tracked modifications, agent commits made in
    the worktree since base_sha, AND newly created untracked files.
    """
    if not target.exists():
        return {"status": "", "diff": "", "files": 0, "untracked": [], "commits": 0}
    try:
        ref = base_sha or "HEAD"

        lossy = False

        def git(*args: str, env=None) -> str:
            nonlocal lossy
            data = subprocess.run(
                ["git", "-C", str(target), *args], capture_output=True,
                check=True, timeout=10, env=env,
            ).stdout
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                if args[0] != "diff":
                    raise
                # A replacement character is safe for display, never for applying a patch.
                lossy = True
                return data.decode("utf-8", errors="replace")

        # A preview must never stage files in the user's index. Preserve existing
        # staged content in a private copy, including linked worktrees' own index.
        untracked = git("ls-files", "-z", "--others", "--exclude-standard").split("\0")[:-1]
        with tempfile.TemporaryDirectory(prefix="swarm-diff-") as tmp:
            env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
            if untracked:
                index = Path(git("rev-parse", "--path-format=absolute", "--git-path", "index").strip())
                preview_index = Path(tmp) / "index"
                if index.is_file():
                    shutil.copyfile(index, preview_index)
                env["GIT_INDEX_FILE"] = str(preview_index)
                git("--literal-pathspecs", "add", "-N", "--", *untracked, env=env)
            status = git("status", "--short", env=env)
            diff = git("diff", "--binary", ref, env=env)
            changed_files = git("diff", "--name-only", "-z", ref, env=env).split("\0")[:-1]

        commits_ahead = 0
        if base_sha:
            cnt = subprocess.run(
                ["git", "-C", str(target), "rev-list", "--count", f"{base_sha}..HEAD"], check=False,
                capture_output=True,
                text=True,
                timeout=4,
            )
            if cnt.returncode == 0 and cnt.stdout.strip().isdigit():
                commits_ahead = int(cnt.stdout.strip())

        return {
            "status": status,
            "diff": diff,
            "preview_only": lossy,
            "files": len(changed_files),
            "changed_files": changed_files,
            "untracked": untracked,
            "commits": commits_ahead,
        }
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        return {"status": "", "diff": f"Error leyendo diff: {exc}", "files": 0, "changed_files": [], "untracked": [], "commits": 0}


def check_apply_patch(repo: Path, diff_text: str) -> dict[str, Any]:
    if not diff_text.strip():
        return {"can_apply": True, "detail": "Sin cambios para aplicar"}
    res = subprocess.run(
        ["git", "-C", str(repo), "apply", "--check", "--whitespace=nowarn", "-"], check=False,
        input=diff_text,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if res.returncode == 0:
        return {"can_apply": True, "detail": "Limpio · sin conflictos"}
    return {"can_apply": False, "detail": res.stderr.strip() or "Conflictos detectados"}


def apply_patch(repo: Path, diff_text: str, commit_message: str | None = None) -> dict[str, Any]:
    if not diff_text.strip():
        return {"ok": True, "message": "No hay cambios para aplicar"}
    chk = check_apply_patch(repo, diff_text)
    if not chk["can_apply"]:
        raise RuntimeError(f"Conflictos al aplicar parche: {chk['detail']}")
    auto_commit = bool(commit_message and commit_message.strip())
    if auto_commit:
        status = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all"], check=False,
            capture_output=True, text=True, timeout=10,
        )
        if status.returncode or status.stdout:
            raise RuntimeError("Hay cambios locales o no se pudo verificar el índice. Aplica sin commit automático.")
    res = subprocess.run(
        ["git", "-C", str(repo), "apply", *(["--index"] if auto_commit else []), "--whitespace=nowarn", "-"], check=False,
        input=diff_text,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git apply falló: {res.stderr.strip()}")
    if auto_commit:
        cm = subprocess.run(
            ["git", "-C", str(repo), "commit", "-m", commit_message.strip()], check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if cm.returncode != 0:
            return {"ok": True, "message": f"Parche aplicado (commit omitido: {cm.stderr.strip()})"}
        return {"ok": True, "message": f"Parche aplicado y commiteado: {commit_message.strip()}"}
    return {"ok": True, "message": f"Parche aplicado limpiamente en {repo}"}


def cleanup_worktree(repo: Path, wt_path: Path, branch: str | None) -> None:
    if wt_path.is_symlink() or wt_path.resolve().parent != WORKTREES_DIR.resolve():
        raise RuntimeError("La ruta no corresponde a un worktree de Swarm.")
    try:
        current = subprocess.run(
            ["git", "-C", str(wt_path), "branch", "--show-current"], check=False,
            capture_output=True, text=True, timeout=5,
        )
        if (not branch or branch != f"swarm/{wt_path.name}" or current.returncode
                or current.stdout.strip() != branch):
            raise RuntimeError("No se pudo verificar la rama del worktree. Se conservó el directorio.")
        # Only Git may remove a registered worktree. Never fall back to rmtree.
        removed = subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(wt_path)], check=False,
            capture_output=True, text=True, timeout=10,
        )
        if removed.returncode:
            raise RuntimeError("Git rechazó la limpieza. Se conservó la rama.")
        # Keep unmerged commits recoverable.
        subprocess.run(
            ["git", "-C", str(repo), "branch", "-d", branch], check=False,
            capture_output=True, text=True, timeout=6,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("No se pudo completar la limpieza con Git.") from exc
