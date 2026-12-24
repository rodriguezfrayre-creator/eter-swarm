"""Unit tests for two-level modularity injection and architecture quality gates."""

from __future__ import annotations

import subprocess
from pathlib import Path

import arch_gate
from slot_runtime import run_quality_gates


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _init_repo(repo: Path) -> None:
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")


def test_external_workspace_without_agents_md_gets_only_global_rule(tmp_path):
    injected = arch_gate.inject_modularity_rules("Base system prompt", tmp_path)
    assert arch_gate.GLOBAL_MODULARITY_MARKER in injected
    assert "500 líneas" in injected
    assert "fragmentación artificial" in injected
    # Must NOT leak eter-swarm's own AGENTS.md or layer map
    assert "[AGENTS.md del proyecto]" not in injected
    assert "Capa 5:" not in injected
    assert "slot_catalog.py" not in injected


def test_workspace_with_agents_md_injects_both_levels_without_duplication(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Reglas Locales\nUsa arquitectura hexagonal.", encoding="utf-8")
    first = arch_gate.inject_modularity_rules("Prompt inicial", tmp_path)
    assert arch_gate.GLOBAL_MODULARITY_MARKER in first
    assert "[AGENTS.md del proyecto]" in first
    assert "Usa arquitectura hexagonal." in first
    # Idempotent: calling twice in the same turn does not duplicate
    second = arch_gate.inject_modularity_rules(first, tmp_path)
    assert second == first
    assert second.count(arch_gate.GLOBAL_MODULARITY_MARKER) == 1
    assert second.count("[AGENTS.md del proyecto]") == 1


def test_quality_gates_runs_repo_test_architecture_pass_and_fail(tmp_path, monkeypatch):
    monkeypatch.delenv(arch_gate.ARCH_GUARD_ENV, raising=False)
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    arch_file = tests_dir / "test_architecture.py"

    arch_file.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    passed = run_quality_gates(tmp_path, [])
    assert len(passed) == 1
    assert passed[0]["ok"] is True
    assert "test_architecture.py" in passed[0]["command"]

    arch_file.write_text("def test_fail():\n    assert False, 'monolith_violation'\n", encoding="utf-8")
    failed = run_quality_gates(tmp_path, [])
    assert len(failed) == 1
    assert failed[0]["ok"] is False
    assert "monolith_violation" in failed[0]["output"]


def test_generic_multilang_gate_new_modular_vs_monolith_and_legacy(tmp_path):
    _init_repo(tmp_path)
    legacy = tmp_path / "legacy.js"
    legacy.write_text("\n".join(f"const x{i} = {i};" for i in range(550)) + "\n", encoding="utf-8")
    _git(tmp_path, "add", "legacy.js")
    _git(tmp_path, "commit", "-m", "initial legacy")

    # 1. Clean cohesive new file (<=500 lines, even in 400-499 range) passes
    good_html = tmp_path / "widget.html"
    good_html.write_text("<div>ok</div>\n" * 440, encoding="utf-8")
    assert arch_gate.check_generic_modularity(tmp_path) is None

    # 2. Legacy file >500 lines edited WITHOUT growing is NOT blocked
    legacy.write_text("\n".join(f"const y{i} = {i};" for i in range(550)) + "\n", encoding="utf-8")
    assert arch_gate.check_generic_modularity(tmp_path) is None

    # 3. Legacy file >500 lines that GROWS IS rejected
    legacy.write_text("\n".join(f"const y{i} = {i};" for i in range(555)) + "\n", encoding="utf-8")
    grown_fail = arch_gate.check_generic_modularity(tmp_path)
    assert grown_fail is not None and grown_fail["ok"] is False
    assert "legacy.js" in grown_fail["output"] and "550" in grown_fail["output"] and "555" in grown_fail["output"]

    # Restore legacy to clean state
    _git(tmp_path, "checkout", "--", "legacy.js")

    # 4. Brand-new .js or .html file >500 lines IS rejected
    big_js = tmp_path / "monolith.js"
    big_js.write_text("\n".join(f"console.log({i});" for i in range(520)) + "\n", encoding="utf-8")
    new_fail = arch_gate.check_generic_modularity(tmp_path)
    assert new_fail is not None and new_fail["ok"] is False
    assert "monolith.js" in new_fail["output"] and "520" in new_fail["output"]
