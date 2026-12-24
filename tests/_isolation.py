"""Test-only bootstrap; call before importing any application modules."""
from pathlib import Path


def isolate_application(root: Path, monkeypatch) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, relative in {
        "HOME": "home",
        "XDG_CONFIG_HOME": "home/.config",
        "XDG_DATA_HOME": "home/.local/share",
        "XDG_CACHE_HOME": "home/.cache",
        "XDG_RUNTIME_DIR": "runtime",
        "CODEX_HOME": "home/.codex",
        "TMPDIR": "tmp",
    }.items():
        directory = root / relative
        directory.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(directory))

    # These paths do not derive from HOME. Redirect them before server's hub
    # initializes directories, config and SQLite during module import.
    import git_ops
    import ollama_ops
    import opencode_ops

    monkeypatch.setattr(git_ops, "WORKTREES_DIR", root / "worktrees")
    monkeypatch.setattr(ollama_ops, "FAIRY_TOOLS_DIR", root / "fairy-tools")
    monkeypatch.setattr(ollama_ops, "list_ollama_models", list)
    monkeypatch.setattr(opencode_ops, "list_opencode_models", lambda force=False: [])

    import config
    import server

    # Import does not inspect the lock; dispatch/failover can do so later.
    monkeypatch.setattr(config, "RECIPE_WORKER_LOCK", root / "recipe-worker.lock")
    monkeypatch.setattr(config, "NOTIFY_BIN", None)
    monkeypatch.setattr(server, "RECIPE_WORKER_LOCK", root / "recipe-worker.lock")
    monkeypatch.setattr(server, "NOTIFY_BIN", None)
