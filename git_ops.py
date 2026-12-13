"""Safe Git worktree, full-diff (incl. untracked & commits), conflict check, and apply helpers."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

WORKTREES_DIR = Path("/tmp/eter-swarm-worktrees")


def git_repo_root(cwd: str) -> Path | None:
    try:
        res = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def git_head_sha(repo: Path) -> str | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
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
    if wt_path.exists():
        shutil.rmtree(wt_path, ignore_errors=True)
    res = subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-b", branch, str(wt_path), base_sha],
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
        # Detect untracked files safely
        untracked_raw = subprocess.run(
            ["git", "-C", str(target), "ls-files", "--others", "--exclude-standard"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
        untracked = [ln.strip() for ln in untracked_raw.splitlines() if ln.strip()]

        # Mark untracked as intent-to-add (-N) so `git diff <ref>` captures their full content
        if untracked:
            subprocess.run(
                ["git", "-C", str(target), "add", "-N", "--", *untracked],
                capture_output=True,
                text=True,
                timeout=8,
            )

        status = subprocess.run(
            ["git", "-C", str(target), "status", "--short"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout

        diff = subprocess.run(
            ["git", "-C", str(target), "diff", "--binary", ref],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout

        commits_ahead = 0
        if base_sha:
            cnt = subprocess.run(
                ["git", "-C", str(target), "rev-list", "--count", f"{base_sha}..HEAD"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if cnt.returncode == 0 and cnt.stdout.strip().isdigit():
                commits_ahead = int(cnt.stdout.strip())

        # Count all changed files (working tree + commits ahead)
        names_raw = subprocess.run(
            ["git", "-C", str(target), "diff", "--name-only", ref],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
        changed_files = [ln.strip() for ln in names_raw.splitlines() if ln.strip()]

        # Undo intent-to-add index markers if desired? Keeping -N in ephemeral worktree is fine,
        # and makes `git status --short` show ` A file` cleanly without altering working files.
        return {
            "status": status,
            "diff": diff,
            "files": len(changed_files),
            "changed_files": changed_files,
            "untracked": untracked,
            "commits": commits_ahead,
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "", "diff": f"Error leyendo diff: {exc}", "files": 0, "changed_files": [], "untracked": [], "commits": 0}


def check_apply_patch(repo: Path, diff_text: str) -> dict[str, Any]:
    if not diff_text.strip():
        return {"can_apply": True, "detail": "Sin cambios para aplicar"}
    res = subprocess.run(
        ["git", "-C", str(repo), "apply", "--check", "--whitespace=nowarn", "-"],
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
    res = subprocess.run(
        ["git", "-C", str(repo), "apply", "--whitespace=nowarn", "-"],
        input=diff_text,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git apply falló: {res.stderr.strip()}")
    if commit_message and commit_message.strip():
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, timeout=10)
        cm = subprocess.run(
            ["git", "-C", str(repo), "commit", "-m", commit_message.strip()],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if cm.returncode != 0:
            return {"ok": True, "message": f"Parche aplicado (commit omitido: {cm.stderr.strip()})"}
        return {"ok": True, "message": f"Parche aplicado y commiteado: {commit_message.strip()}"}
    return {"ok": True, "message": f"Parche aplicado limpiamente en {repo}"}


def cleanup_worktree(repo: Path, wt_path: Path, branch: str | None) -> None:
    try:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(wt_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    if wt_path.exists():
        shutil.rmtree(wt_path, ignore_errors=True)
    if branch:
        try:
            subprocess.run(
                ["git", "-C", str(repo), "branch", "-D", branch],
                capture_output=True,
                text=True,
                timeout=6,
            )
        except (OSError, subprocess.SubprocessError):
            pass
