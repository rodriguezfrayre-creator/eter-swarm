"""Project-local feedback. Store bounded categories and measurements, never prompts."""

import json
import logging
import sqlite3
import time
from collections import defaultdict

import db

log = logging.getLogger(__name__)


def save(flow, results, verification):
    try:
        _record(flow, results, verification)
    except Exception:  # noqa: BLE001 - optional analytics cannot interrupt publication
        log.warning("No se pudieron guardar métricas opcionales de misión")


def _record(flow, results, verification):
    if not flow.get("mission_id") or not flow.get("project_id"):
        return
    mid = flow["mission_id"]
    report = flow.get("verified") or {}
    usage = defaultdict(list)
    for event in db.list_mission_events(mid, include_usage=True):
        if event["event"] == "model_usage" and event["revision"] == flow["revision"]:
            usage[event["task_id"]].append(event["details"])
    rows = []
    for t in flow["plan"]["tasks"]:
        key = t["task_id"]
        stat = flow.get("performance", {}).get(key)
        if not stat or key in flow.get("checkpoint", {}):
            continue
        calls = usage[key]
        known = bool(calls) and all(
            type(d.get(k)) is int and k not in (d.get("partial_metrics") or [])
            for d in calls
            for k in ("input_tokens", "output_tokens")
        )
        tokens = (
            sum(d["input_tokens"] + d["output_tokens"] for d in calls)
            if known
            else None
        )
        status = results[key]["status"]
        if status != "DONE":
            outcome = "blocked" if status == "BLOCKED" else "failed"
        elif flow.get("applied") and report.get("checked"):
            outcome = "repaired" if flow.get("repair_categories") else "passed"
        elif report and not report.get("ok") and len(results) == 1:
            outcome = "failed"
        else:
            outcome = "unverified"
        route = flow.get("routing", {}).get(key, {})
        model = route.get("model") or (calls[-1].get("model") if calls else "Auto")
        causes = flow.get("repair_categories") or report.get("categories") or []
        rows.append(
            (
                flow["project_id"],
                mid,
                flow["revision"],
                key,
                stat["agent"],
                str(model)[:96],
                stat["kind"],
                outcome,
                stat["ms"],
                tokens,
                stat["budget"],
                ",".join(sorted(causes))[:128],
                json.dumps(flow.get("preferences", [])),
                time.time(),
                report.get("level", "sin verificar"),
            )
        )
    with db._conn(timeout=0.2) as con:
        con.executemany(
            "INSERT OR REPLACE INTO mission_performance VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )


def undo(flow):
    try:
        with db._conn(timeout=0.2) as con:
            con.execute(
                "UPDATE mission_performance SET outcome='reverted' WHERE project=? AND mission=?",
                (flow["project_id"], flow["mission_id"]),
            )
    except (KeyError, sqlite3.Error):
        log.warning("No se pudo marcar la reversión")


def stats(pid):
    if not pid:
        return []
    with db._conn(timeout=0.3) as con:
        return [
            dict(row)
            for row in con.execute(
                """
        SELECT agent,model,kind,count(*) AS attempts,
         sum(outcome='passed') AS first_pass, sum(outcome='repaired') AS repaired,
         sum(outcome IN ('failed','reverted','blocked')) AS failed,
         sum(outcome='unverified') AS unverified,
         sum(level='pruebas' AND outcome IN ('passed','repaired')) AS tested,
         round(avg(ms)) AS mean_ms, count(tokens) AS measured, sum(tokens) AS tokens,
         sum(case when tokens>budget then 1 else 0 end) AS over_budget
        FROM (SELECT * FROM mission_performance WHERE project=? ORDER BY stamp DESC LIMIT 400)
        GROUP BY agent,model,kind ORDER BY attempts DESC,agent,kind,model""",
                (pid,),
            )
        ]


def rating(r):
    n = r["attempts"] - r["unverified"]
    if n < 3:
        return None
    quality = (r["first_pass"] + 0.5 * r["repaired"] + 1) / (n + 2)
    # Outcomes dominate. Penalize repeated overruns and slow tasks only as tie-breakers.
    penalty = 0.04 * (r["over_budget"] or 0) / max(1, r["measured"]) + 0.02 * min(
        1, r["mean_ms"] / 300000
    )
    return quality - penalty


def advice(pid, kind):
    try:
        groups = stats(pid)
        top = sorted(
            [r for r in groups if r["kind"] == kind and rating(r) is not None],
            key=rating,
            reverse=True,
        )
        with db._conn(timeout=0.2) as con:
            rows = con.execute(
                "SELECT causes,prefs,outcome FROM mission_performance WHERE project=? AND kind=? ORDER BY stamp DESC LIMIT 20",
                (pid, kind),
            ).fetchall()
        tags = list(
            dict.fromkeys(
                tag
                for row in rows
                if row["outcome"] in ("passed", "repaired")
                for tag in json.loads(row["prefs"])
            )
        )
        issues = sorted({g for r in rows for g in r["causes"].split(",") if g})
        return {"ranked": top, "preferences": tags[:6], "recurring": issues[:6]}
    except (sqlite3.Error, ValueError):
        return {"ranked": [], "preferences": [], "recurring": []}


def favorites(rows):
    return list(dict.fromkeys(r["agent"] for r in rows if rating(r) >= 0.65))


def pick_model(choice, rows, sid, models, quota, images):
    from mission_routing import _remaining, _vision

    if _remaining(quota) <= 40:
        return choice
    records = [r for r in rows if r["agent"] == sid]
    current = next((rating(r) for r in records if r["model"] == choice["model"]), 0.55)
    for r in records:
        if rating(r) < max(0.65, current + 0.1):
            continue
        for model in models:
            if (
                r["model"] == model.get("slug")
                and choice["effort"] in (model.get("efforts") or [])
                and (not images or _vision(model))
            ):
                return dict(
                    choice,
                    model=r["model"],
                    reason=choice["reason"] + " Historial del proyecto.",
                )
    return choice
