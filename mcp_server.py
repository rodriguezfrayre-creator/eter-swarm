#!/usr/bin/env python3
"""
Minimal zero-dependency MCP Server (JSON-RPC 2.0 over stdio) for .eter Swarm.
Expose project context and progress. Only the Studio user approves a plan.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from typing import Any

BASE_URL = "http://127.0.0.1:7700"

TOOLS = [
    {
        "name": "swarm_status",
        "description": "Get live status of all .eter Swarm units (Codex, Fairy Local and OpenCode Go), active project, and running tasks.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "swarm_diff",
        "description": "Inspect full Git diff (tracked + untracked + commits + conflict pre-check + quality gates) for a slot.",
        "inputSchema": {
            "type": "object",
            "properties": {"slot_id": {"type": "integer", "minimum": 1, "maximum": 7}},
            "required": ["slot_id"],
        },
    },
    {
        "name": "swarm_read_docs",
        "description": "Read shared project docs (CONTEXTO_ETER.md, SPEC.md, ARCHITECTURE.md, DECISIONS.md) for the active project.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "swarm_write_doc",
        "description": "Update one shared Markdown document (CONTEXTO_ETER.md, SPEC.md, ARCHITECTURE.md, DECISIONS.md).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_name": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["doc_name", "content"],
        },
    },
    {
        "name": "swarm_chat_read",
        "description": "Read recent user and IA Leader messages in the active project.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "swarm_inbox_read",
        "description": "Read pending messages sent to UNIT-00 Antigravity Supervisor in Chat Estudio.",
        "inputSchema": {
            "type": "object",
            "properties": {"pending_only": {"type": "boolean", "default": True}},
        },
    },
    {
        "name": "swarm_knowledge_add",
        "description": "Consolidate a new fact or ACE procedural rule into UNIT-06 Fairy Local's persistent KNOWLEDGE.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "summary": {"type": "string"},
                "tags": {"type": "string", "default": "supervisor,ace"},
            },
            "required": ["topic", "summary"],
        },
    },
]


def http_json(path: str, method: str = "GET", body: dict[str, Any] | None = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def call_tool(name: str, args: dict[str, Any]) -> Any:
    if name == "swarm_status":
        st = http_json("/api/state")
        return {
            "active_project": st.get("active_project"),
            "game_mode": st.get("game_mode"),
            "orchestration": st.get("orchestration"),
            "slots": [
                {
                    "id": s["id"],
                    "code": s["code"],
                    "name": s["name"],
                    "reserved": s.get("reserved", False),
                    "logged_in": s["runtime"]["auth"]["logged_in"],
                    "status": s["runtime"]["status"],
                    "model": s["runtime"].get("active_model") or s["recommended"]["model"],
                }
                for s in st["slots"]
            ],
        }
    if name == "swarm_diff":
        return http_json(f"/api/slots/{int(args['slot_id'])}/diff")
    if name == "swarm_read_docs":
        return http_json("/api/docs")
    if name == "swarm_write_doc":
        return http_json(
            "/api/docs",
            method="POST",
            body={"doc_name": args["doc_name"], "content": args["content"]},
        )
    if name == "swarm_chat_read":
        st = http_json("/api/state")
        return {"project": st.get("active_project"), "chat_messages": [m for m in st.get("chat_messages", []) if m.get("cognitive_mode")=="HITL"][-20:]}
    if name == "swarm_inbox_read":
        pending = "true" if args.get("pending_only", True) else "false"
        return http_json(f"/api/supervisor/inbox?pending={pending}")
    if name == "swarm_knowledge_add":
        return http_json(
            "/api/knowledge",
            method="POST",
            body={
                "topic": args["topic"],
                "summary": args["summary"],
                "tags": args.get("tags", "supervisor,ace"),
                "origin": "antigravity-mcp",
            },
        )
    raise ValueError(f"Tool desconocida: {name}")


def send(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except ValueError:
            continue
        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        try:
            if method == "initialize":
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": "eter-swarm-mcp", "version": "2.0.0"},
                        },
                    }
                )
            elif method == "notifications/initialized":
                continue
            elif method == "tools/list":
                send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            elif method == "tools/call":
                res = call_tool(params.get("name", ""), params.get("arguments") or {})
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"content": [{"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)}]},
                    }
                )
            elif req_id is not None:
                send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
        except Exception as exc:  # noqa: BLE001 - return a JSON-RPC error without stopping the server
            if req_id is not None:
                send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}})


if __name__ == "__main__":
    main()
