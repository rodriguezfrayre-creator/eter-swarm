"""Phase 1 MVP Pro automated verification suite for .eter Swarm."""
from __future__ import annotations

import subprocess
from pathlib import Path

import db
import git_ops
import server


def _init_temp_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "tester"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@local.dev"], check=True)
    (repo / "hello.txt").write_text("line1\nline2\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)
    return repo


def test_git_worktree_captures_untracked_and_commits_and_applies(tmp_path: Path) -> None:
    repo = _init_temp_repo(tmp_path)
    wt, branch, base_sha = git_ops.create_worktree(repo, 3, "testrun123")
    try:
        # 1. Modify tracked file and commit inside worktree
        (wt / "hello.txt").write_text("line1\nline2-edited\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(wt), "add", "hello.txt"], check=True)
        subprocess.run(["git", "-C", str(wt), "commit", "-m", "agent commit"], check=True, capture_output=True)
        # 2. Create brand new untracked file
        (wt / "brand_new.py").write_text("print('hi')\n", encoding="utf-8")

        info = git_ops.get_full_diff(wt, base_sha)
        assert info["commits"] == 1
        assert "brand_new.py" in info["changed_files"]
        assert "hello.txt" in info["changed_files"]
        assert "print('hi')" in info["diff"]
        assert "line2-edited" in info["diff"]

        chk = git_ops.check_apply_patch(repo, info["diff"])
        assert chk["can_apply"] is True

        res = git_ops.apply_patch(repo, info["diff"], commit_message="feat: apply worktree")
        assert res["ok"] is True
        assert (repo / "brand_new.py").exists()
        assert "line2-edited" in (repo / "hello.txt").read_text(encoding="utf-8")
    finally:
        git_ops.cleanup_worktree(repo, wt, branch)
    assert not wt.exists()


def test_git_conflict_detection(tmp_path: Path) -> None:
    repo = _init_temp_repo(tmp_path)
    wt, branch, base_sha = git_ops.create_worktree(repo, 3, "conflictrun")
    try:
        (wt / "hello.txt").write_text("agent-change\nline2\n", encoding="utf-8")
        (repo / "hello.txt").write_text("main-diverged\nline2\n", encoding="utf-8")
        info = git_ops.get_full_diff(wt, base_sha)
        chk = git_ops.check_apply_patch(repo, info["diff"])
        assert chk["can_apply"] is False
    finally:
        git_ops.cleanup_worktree(repo, wt, branch)


def test_supervisor_routing_preserves_architect_and_reserved_and_local() -> None:
    models = [
        {"slug": "gpt-6.1-terra", "display_name": "GPT-6.1 Terra", "context_window": 500000, "default_effort": "low", "efforts": ["low", "medium", "high"]},
        {"slug": "gpt-6.1-sol", "display_name": "GPT-6.1-Sol", "context_window": 500000, "default_effort": "medium", "efforts": ["low", "medium", "high"]},
        {"slug": "gpt-6-astra", "display_name": "GPT-6-Astra", "context_window": 272000, "default_effort": "low", "efforts": ["low", "medium", "high", "xhigh"]},
        {"slug": "gpt-6-luna", "display_name": "GPT-6-Luna", "context_window": 272000, "default_effort": "medium", "efforts": ["low", "medium", "high"]},
    ]
    # Architect must stay on Astra even if prompt mentions "tema" and "visual"
    arch_cfg = {"id": 1, "specialty": "architecture", "provider": "codex", "reserved": False}
    rec_arch = server.supervisor_recommend(arch_cfg, models, prompt_hint="Propuesta de arquitectura con tema Sekai y previews visuales")
    assert rec_arch["model"] == "gpt-6-astra"
    assert rec_arch["effort"] == "high"

    # Reserved slot (UNIT-02 in descanso laboral) stays on Luna/low
    res_cfg = {"id": 2, "specialty": "visual", "provider": "codex", "reserved": True}
    rec_res = server.supervisor_recommend(res_cfg, models, prompt_hint="Diseña pantalla")
    assert rec_res["model"] == "gpt-6-luna"
    assert rec_res["effort"] == "low"

    # Local Ollama slot
    local_models = [{"slug": "qwen3.5:4b-q8_0", "display_name": "qwen3.5:4b-q8_0 (Local)", "context_window": 32768, "default_effort": "medium", "efforts": ["low", "medium", "high"]}]
    loc_cfg = {"id": 6, "specialty": "local", "provider": "ollama", "reserved": False}
    rec_loc = server.supervisor_recommend(loc_cfg, local_models, prompt_hint="Refactoriza módulo")
    assert rec_loc["model"] == "qwen3.5:4b-q8_0"


def test_qa_verdict_and_quota_error_parsers() -> None:
    assert server.parse_qa_verdict("Todo limpio.\nVEREDICTO: APROBADO") == "APPROVED"
    assert server.parse_qa_verdict("Falta validar nulos.\nVEREDICTO: CAMBIOS REQUERIDOS") == "CHANGES_REQUESTED"
    assert server.parse_qa_verdict("Sin veredicto explícito") == "UNKNOWN"
    assert server.is_quota_error('{"status":429,"error":"rate_limit_exceeded"}') is True
    assert server.is_quota_error("insufficient_quota on account") is True
    assert server.is_quota_error("syntax error on line 4") is False


def test_sqlite_pipeline_and_run_persistence(tmp_path: Path) -> None:
    dbp = tmp_path / "test_swarm.db"
    db.init_db(dbp)
    db.save_pipeline(
        {
            "id": "p1",
            "title": "Test Pipe",
            "goal": "Test",
            "cwd": "/tmp",
            "status": "done",
            "stage": "Aprobado por QA",
            "qa_verdict": "APPROVED",
            "repair_rounds": 1,
            "planner_slot": 1,
            "builder_slot": 3,
            "qa_slot": 4,
            "quality_gates": [{"command": "pytest", "ok": True}],
            "summary": "OK",
        },
        db_path=dbp,
    )
    pipes = db.list_pipelines(5, db_path=dbp)
    assert len(pipes) == 1
    assert pipes[0]["qa_verdict"] == "APPROVED"
    assert pipes[0]["repair_rounds"] == 1
    assert pipes[0]["quality_gates"][0]["ok"] is True
