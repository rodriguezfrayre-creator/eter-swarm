"""Verification and recovery for approved, ordinary file-editing missions."""

import asyncio
import logging
from copy import deepcopy

import mission_checks as checks
import mission_events
import visual_review
import mission_lessons
from mission_workspace import Workspace

log = logging.getLogger(__name__)


def prepare_plan(flow, project, write):
    for name in (
        "checkpoint",
        "recoveries",
        "performance",
        "repair_categories",
        "stage_key",
        "verified",
        "can_rollback",
        "applied",
        "checks",
        "substitutes",
        "isolate",
        "applying",
        "recovery",
        "can_resume",
    ):
        flow.pop(name, None)
    if not write or flow.get("allow_admin") or flow.get("skill_install"):
        return ""
    flow.update(isolate=True, checks=checks.checks_for(project))
    assigned = {task["role"] for task in flow["plan"]["tasks"]}
    # Only units explicitly included in this revision can cover another worker.
    pool = {
        role: sid
        for role, sid in flow["roles"].items()
        if role in assigned and sid in (1, 2, 3, 4, 5) and "solo lectura" not in role
    }
    if len(pool) > 1:
        flow["substitutes"] = pool
    info = "Cambios en copia aislada y validación antes de aplicar. Una corrección local como máximo."
    if flow.get("substitutes"):
        info += " Si falta cuota antes de iniciar, otra unidad de código del plan podrá cubrir la tarea."
    if flow["checks"]:
        info += "\nPruebas del proyecto\n" + "\n".join("• " + s for s in flow["checks"])
    return "\n\n" + info


def workspace(pid, flow):
    return Workspace(
        flow["cwd"], checks.storage(pid, flow["stage_key"]), scope=flow.get("scope", ())
    )


def recoverable(flow):
    return (
        flow.get("state") == "EXECUTING"
        and flow.get("isolate")
        and flow.get("stage_key")
        and not any(
            flow.get(k)
            for k in (
                "applying",
                "applied",
                "allow_network",
                "allow_admin",
                "skill_install",
                "had_files",
                "had_deliveries",
            )
        )
        and flow.get("plan")
        and flow.get("recoveries", int(bool(flow.get("recovery")))) < 3
    )


def checkpoint(flow):
    """Reconstruct the pending graph, keeping direct dependency results private."""
    completed = {}
    plan = deepcopy(flow["plan"])
    for task in plan["tasks"]:
        if task["status"] == "done" and task["output"]:
            completed[task["task_id"]] = task["output"]
        task.update(status="pending", output=None)
    flow.update(
        state="WAITING_APPROVAL",
        plan=plan,
        busy=False,
        approved=None,
        checkpoint=completed,
        revision=flow["revision"] + 1,
        recovery=True,
        recoveries=flow.get("recoveries", 0) + 1,
        can_resume=False,
        events=[],
        error=None,
    )
    return (
        "Se interrumpió la ejecución local. Conservé la copia y "
        + str(len(completed))
        + " pasos completados. Puede haber cambios parciales en los demás pasos. "
        "Revisa el plan y aprueba de nuevo para continuar solo lo pendiente."
    )


def restore(flow, tasks):
    results = {}
    for key, output in flow.get("checkpoint", {}).items():
        tasks[key].update(status="done", output=output)
        results[key] = {
            "status": "DONE",
            "summary": "Recuperada del punto de control",
            "output": output,
            "error_detail": None,
        }
    return results


async def select_worker(coordinator, pid, flow, task, sid, failed=False):
    if not flow.get("substitutes") or task["role"] not in flow["substitutes"]:
        return sid
    available = await coordinator.roster()
    if not failed and available.get(sid) == task["role"]:
        return sid
    import mission_insights
    import mission_strategy

    memory = await asyncio.to_thread(
        mission_insights.advice, pid, mission_strategy.category(task["instruction"])
    )
    preferred = mission_insights.favorites(memory["ranked"])
    pool = sorted(
        flow["substitutes"].items(),
        key=lambda pair: (
            preferred.index(pair[1]) if pair[1] in preferred else len(preferred)
        ),
    )
    for role, other in pool:
        if other != sid and available.get(other) == role:
            await coordinator.report(
                pid, sid, "Worker", "error", task["task_id"], "No se inició la tarea"
            )
            await coordinator.report(
                pid,
                other,
                "Worker",
                "working",
                task["task_id"],
                "Relevo",
                chat=f"**{task['task_id']}** · {role.split(' · ')[1] if ' · ' in role else role} cubre la tarea antes de iniciar.",
            )
            return other
    raise RuntimeError("No hay relevo con cuota suficiente para la tarea.")


async def validate(ws, flow, root):
    snapshot = await asyncio.to_thread(ws.review_snapshot)
    changes = list(snapshot)
    if not changes:
        return [], {"ok": True, "checked": [], "issues": [], "categories": []}
    if flow.get("strategy") == "Flash":
        import mission_strategy

        allowed = set(mission_strategy.PATHS.findall(flow["plan"]["objective"]))
        outside = [p for p in changes if p not in allowed]
        if outside:
            return snapshot, {
                "ok": False,
                "level": "fallida",
                "checked": [],
                "issues": ["Flash cambió archivos fuera del encargo."],
                "categories": ["limits"],
            }
    async with asyncio.timeout(240):
        token = visual_review.direction.set(flow.get("design"))
        try:
            report = await checks.verify(root, changes, flow["cwd"], flow["checks"])
        finally:
            visual_review.direction.reset(token)
    return snapshot, report


async def finish(coordinator, pid, flow, ws, root, results, repair):
    leader = flow["leader_id"]

    async def status(line):
        await coordinator.report(
            pid, leader, "Leader", "working", "EXECUTING", "Verificación", chat=line
        )

    if any(r["status"] != "DONE" for r in results.values()):
        return "No se aplicó la copia porque quedaron tareas sin completar."
    await status("Compruebo los cambios en la copia antes de aplicarlos.")
    try:
        changes, report = await validate(ws, flow, root)
        if not changes:
            return "La copia no contiene cambios publicables."
        flow["verified"] = report
        failed_categories = report["categories"]
        if (
            not report["ok"]
            and "config" not in report["categories"]
            and "limits" not in report["categories"]
        ):
            await status(
                "La revisión detectó fallos. Intentaré una corrección local y volveré a comprobarla."
            )
            before = set(changes)
            flow["repair_categories"] = sorted(failed_categories)
            if await repair(list(changes), report["issues"]):
                changes, second = await validate(ws, flow, root)
                if not changes or set(changes) != before:
                    return "Corrección fuera del alcance de los archivos revisados. No se aplicó la copia."
                flow["verified"] = second
                report = second
        if not report["ok"]:
            return "No se aplicó la copia. " + " · ".join(report["issues"][:3])
        flow["applying"] = True
        await status("Validación superada. Aplicando cambios con respaldo.")
        # Do not allow cancellation to leave an unobserved commit thread running.
        job = asyncio.create_task(asyncio.to_thread(ws.commit, reviewed=changes))
        try:
            applied = await asyncio.shield(job)
        except asyncio.CancelledError:
            await job
            await asyncio.to_thread(ws.rollback)
            raise
        except (OSError, ValueError, RuntimeError):
            try:
                await asyncio.to_thread(ws.rollback)
            except (OSError, ValueError, RuntimeError):
                return "Conflicto durante la aplicación. Revisa la copia y el respaldo antes de continuar."
            return "Conflicto al aplicar. Se revirtieron las escrituras de esta misión."
        flow.update(applied=len(applied), can_rollback=bool(applied), applying=False)
        mission_events.record(flow, "copy_applied")
        try:
            mission_lessons.remember(
                pid,
                failed_categories,
                applied,
                report["checked"],
                bool(failed_categories),
            )
        except Exception:  # noqa: BLE001 - optional memory must never interrupt a committed transaction
            log.warning("No se pudo registrar la lección del proyecto")
        try:
            await asyncio.to_thread(ws.release_tree)
        except (RuntimeError, OSError):
            log.warning("La copia temporal no se pudo liberar")
        detail = ", ".join(report["checked"]) or "sin verificar funcionalmente"
        if report.get("level") == "parcial":
            detail += " · alcance parcial"
        await status(
            (
                "Se aplicó un archivo"
                if len(applied) == 1
                else f"Se aplicaron {len(applied)} archivos"
            )
            + f" con respaldo. Comprobaciones · {detail}."
        )
        return ""
    except Exception as exc:  # noqa: BLE001 - never publish an unchecked tree
        log.warning("No se completó la revisión %s: %s", pid, type(exc).__name__)
        return "No se pudo completar la comprobación aislada. Revisa los permisos, los cambios y las pruebas del proyecto."
