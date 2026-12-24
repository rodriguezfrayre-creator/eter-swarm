"""Shared in-memory runtime state containers for .eter Swarm (zero circular imports)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

QUOTA_CACHE: dict[int, tuple[float, dict[str, Any]]] = {}
# Only dashboard refreshes can reuse a directory scan. Routing always checks disk.
QUOTA_SCANS: dict[int, tuple[Path, float]] = {}

# Singleton runtime instances populated at startup by server.py
hub: Any = None
fairy_ops: Any = None
rounds: Any = None


def quota_cache() -> dict[int, tuple[float, dict[str, Any]]]:
    srv = sys.modules.get("server")
    if srv is not None and hasattr(srv, "_QUOTA_CACHE"):
        return srv._QUOTA_CACHE
    return QUOTA_CACHE


def quota_scans() -> dict[int, tuple[Path, float]]:
    srv = sys.modules.get("server")
    if srv is not None and hasattr(srv, "_QUOTA_SCANS"):
        return srv._QUOTA_SCANS
    return QUOTA_SCANS


def resolve(name: str, default: Any) -> Any:
    """Resolve a symbol honoring runtime monkeypatches on `server` without circular imports."""
    srv = sys.modules.get("server")
    if srv is not None and hasattr(srv, name):
        return getattr(srv, name)
    return default


def register_singletons(hub_inst: Any, fairy_ops_inst: Any, rounds_inst: Any) -> None:
    global hub, fairy_ops, rounds
    hub = hub_inst
    fairy_ops = fairy_ops_inst
    rounds = rounds_inst
