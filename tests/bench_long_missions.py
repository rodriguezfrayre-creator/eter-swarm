"""Run explicitly via pytest -s. Uses conftest's isolated Swarm, no agent calls."""
import gc
import json
import sqlite3
import statistics
import time
import tracemalloc

import opencode_ops
import server


def _latency(label, count, operation):
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        operation()
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    print(f"{label}: median={statistics.median(samples):.3f} ms, "
          f"p95={samples[(95 * count - 1) // 100]:.3f} ms, n={count}")


def _heap(label, operation):
    gc.collect()
    tracemalloc.start()
    try:
        operation()
        retained, peak = tracemalloc.get_traced_memory()
        print(f"{label}: retained={retained / 2**20:.3f} MiB, peak={peak / 2**20:.3f} MiB")
    finally:
        tracemalloc.stop()


def test_snapshot_latency(monkeypatch):
    monkeypatch.setattr(server.ollama_ops, "is_game_mode_active", lambda: False)
    server.hub.snapshot()
    _latency("SwarmHub.snapshot", 120, server.hub.snapshot)


def test_log_memory():
    units = [server.SlotRuntime(slot_id=i, status="running") for i in (4, 5, 7)]

    def emit():
        for rt in units:
            for i in range(20_000):
                rt.record_event({"ts": time.time(), "kind": "tool", "text": f"{i}-" + "x" * 1000})
            tail = rt.to_public()["events"]
            assert len(tail) == 120 and tail[-1]["text"].startswith("19999-")

    _heap("60,000 tool events", emit)


def test_usage_scan(tmp_path):
    path = tmp_path / "usage.sqlite"
    now = int(time.time() * 1000)
    rows = [
        json.dumps({"model": {"providerID": provider, "id": "test"}, "cost": 0.00001,
                    "tokens": {"input": 70}, "output": "a" * 2000})
        for provider in ("opencode-go", "other")
    ]
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE session_message(type TEXT, time_created INTEGER, data TEXT)")
        con.executemany("INSERT INTO session_message VALUES ('assistant', ?, ?)",
                        ((now, rows[int(i % 5 != 0)]) for i in range(12_000)))
    con.close()

    def scan():
        usage = opencode_ops.read_opencode_go_usage(db_path=path)
        assert usage["totals"]["tokens_all"] == 168_000

    _heap("OpenCode 12,000 rows", scan)
    _latency("OpenCode full scan", 7, scan)
