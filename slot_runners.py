"""Facade re-exporting provider execution runners (Ollama, OpenCode, Codex)."""

from __future__ import annotations

from runner_codex import parse_codex_jsonl, run_codex
from runner_ollama import run_ollama
from runner_opencode import run_opencode

__all__ = ["parse_codex_jsonl", "run_codex", "run_ollama", "run_opencode"]
