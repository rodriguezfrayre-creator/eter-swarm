"""Read only Claude Code's usage control message. No prompt or stored session."""

import asyncio
import json
import math
import time
from datetime import datetime

TTL = 120
RETRY = 60
_cache = {"available": False}
_next = 0.0
_lock = asyncio.Lock()
_generation = 0


def clear():
    global _cache, _next, _generation
    _generation += 1
    _cache = {"available": False}
    _next = 0.0


def snapshot():
    # Snapshots are synchronous and never start a CLI or touch the network.
    if _cache.get("available") and time.time() >= _cache["checked_at"] + 2 * TTL:
        return {"available": False}
    result = dict(_cache)
    if result.get("available"):
        for window in ("primary", "secondary"):
            reset = result.get(window + "_resets_at")
            if reset is not None and reset <= time.time():
                result.pop(window + "_free", None)
                result.pop(window + "_resets_at", None)
        result["available"] = "primary_free" in result or "secondary_free" in result
    return result


def parse(data, now):
    if not isinstance(data, dict) or data.get("rate_limits_available") is not True:
        return {"available": False}
    limits = data.get("rate_limits")
    if not isinstance(limits, dict):
        return {"available": False}
    public = {}
    for key, window in (("five_hour", "primary"), ("seven_day", "secondary")):
        values = limits.get(key)
        if not isinstance(values, dict):
            continue
        used = values.get("utilization")
        if used is None:
            used = values.get("utilization_precise")
        if type(used) not in (float, int) or not (0 <= used <= 100):
            continue
        raw = values.get("resets_at")
        if raw is not None:
            try:
                stamp = datetime.fromisoformat(raw)
                if stamp.tzinfo is None or stamp.timestamp() <= now:
                    continue
                public[window + "_resets_at"] = int(stamp.timestamp())
            except (TypeError, ValueError, OverflowError, OSError):
                continue
        public[window + "_free"] = round(100 - used, 2)
    if not public:
        return {"available": False}
    return dict(public, available=True, plan="claude", checked_at=int(now))


async def read(run):
    requests = [
        {
            "type": "control_request",
            "request_id": action,
            "request": {"subtype": action},
        }
        for action in ("initialize", "get_usage")
    ]
    code, out = await run(
        [
            "-p",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "",
            "--no-session-persistence",
        ],
        b"".join(json.dumps(req).encode() + b"\n" for req in requests),
        timeout=12,
    )
    if not code:
        for line in out.splitlines():
            event = json.loads(line)
            if not isinstance(event, dict) or event.get("type") != "control_response":
                continue
            reply = event.get("response")
            if (
                isinstance(reply, dict)
                and reply.get("request_id") == "get_usage"
                and reply.get("subtype") == "success"
            ):
                return parse(reply.get("response"), time.time())
    return {"available": False}


async def refresh(run):
    global _cache, _next
    async with _lock:
        if time.monotonic() < _next:
            return snapshot()
        generation = _generation
        try:
            value = await read(run)
        except (OSError, TimeoutError, ValueError, RecursionError):
            value = {"available": False}
        if generation == _generation:
            _cache = value
            seconds = TTL if value["available"] else RETRY
            resets = [
                value[k]
                for k in ("primary_resets_at", "secondary_resets_at")
                if k in value
            ]
            if resets:
                seconds = min(seconds, max(1, math.ceil(min(resets) - time.time())))
            _next = time.monotonic() + seconds
        return snapshot()
