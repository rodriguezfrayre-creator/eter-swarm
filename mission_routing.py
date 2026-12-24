"""Selección local y determinista para los turnos automáticos de Codex."""

import json
import re

# Mismo orden que server.VALID_EFFORTS, sin importar ni iniciar el servidor.
_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")
# Preferencias de supervisor_recommend sin fijar versiones del catálogo.
_FAMILIES = {
    "luna": ("luna", "sol"),
    "sol": ("sol", "astra"),
    "astra": ("astra", "sol"),
    "terra": ("terra", "astra", "sol"),
}
_PROFILES = {
    "ops": ("luna", "low", "Tarea breve u operativa"),
    "coding": ("sol", "medium", "Implementación de código"),
    "visual": ("terra", "medium", "Diseño visual"),
    "architecture": ("astra", "high", "Análisis de arquitectura"),
    "audit": ("astra", "high", "Auditoría y revisión de riesgos"),
    "plan": ("astra", "high", "Planificación de la misión"),
    "summary": ("sol", "medium", "Síntesis de resultados"),
    "complex": ("astra", "high", "Tarea compleja"),
}


def _read(payload: str) -> dict:
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _profile(slot, recommendation, system, data, worker):
    # Solo señales de la tarea actual. No interpretar órdenes de enrutamiento,
    # historiales, guías, resultados ni el texto de las dependencias.
    fields = (
        ("instruction",) if worker else ("changes", "idea", "question", "objective")
    )
    text = next(
        (data[k] for k in fields if isinstance(data.get(k), str)), ""
    ).casefold()
    role = system.strip().partition("\n")[0].casefold()
    phase = data.get("phase")
    related = data.get("dependencies" if worker else "results")
    many = isinstance(related, dict) and len(related) >= 4
    deep = re.search(
        r"\b(arquitectura|architecture|seguridad|security|auditoría|audita|audit|"
        r"migración|migrar|migration|concurrencia|refactor\w*|depura\w*|debug\w*|"
        r"complej[ao]|complex|optimización|rendimiento)\b",
        text,
    )
    complex_task = bool(deep) or many or len(text) >= 1500
    if not worker and re.match(r"(?:eres (?:el )?)?(?:ia )?cr[ií]tic[oa]?\b", role):
        kind = "audit"
    elif not worker and phase == "COMPLETED":
        kind = "summary"
    elif not worker and phase in ("PLANNING", "DEBATING", "WAITING_APPROVAL"):
        kind = "plan"
    elif complex_task:
        kind = "complex"
    elif re.search(
        r"\b(resume|resumen|breve|typo|readme|ortografía|traduce|commit|saludo)\b", text
    ):
        kind = "ops"
    elif re.search(
        r"\b(css|interfaz|maqueta|tipografía|frontend|ui|ux|layout)\b", text
    ):
        kind = "visual"
    elif re.search(
        r"\b(implementa\w*|programa\w*|api|backend|endpoint|función|pytest)\b", text
    ):
        kind = "coding"
    elif not worker and isinstance(data.get("question"), str) and len(text) < 120:
        kind = "ops"
    else:
        kind = slot.get("specialty") or recommendation.get("kind")
        if kind not in _PROFILES:
            kind = "coding"

    family, effort, reason = _PROFILES[kind]
    if complex_task and kind == "summary":
        family, effort = "astra", "high"
    intensive = re.search(r"\b(crític[ao]|critical|exhaustiv[ao]|integral)\b", text)
    if effort == "high" and (many or len(text) >= 3000 or intensive):
        effort = "xhigh"
    return family, effort, reason


def _vision(model):
    # read_slot_models no conserva las modalidades. Sin datos explícitos,
    # aceptar únicamente el modelo visual preferente de supervisor_recommend.
    flags = [
        model[k] for k in ("supports_vision", "supports_images", "vision") if k in model
    ]
    if "input_modalities" in model:
        modes = model["input_modalities"]
        flags.append(isinstance(modes, (list, tuple)) and "image" in modes)
    return (
        all(flag is True for flag in flags)
        if flags
        else model["slug"] == "gpt-6.1-terra"
    )


def _remaining(quota):
    if quota.get("unlimited") or quota.get("available") is False:
        return 100
    windows = (quota.get(k) for k in ("primary_free", "secondary_free", "monthly_free"))
    return min(
        (v for v in windows if type(v) in (int, float) and 0 <= v <= 100), default=100
    )


def _unavailable(reason):
    return {"model": "", "effort": "", "reason": reason}


def choose(
    slot: dict,
    models: list[dict],
    recommendation: dict,
    *,
    system: str,
    payload: str,
    worker: bool,
    images: bool,
    quota: dict,
) -> dict:
    """Devuelve una pareja del catálogo. Si ambos campos están vacíos, no despachar."""
    if not models:
        return _unavailable("El catálogo de modelos está vacío.")
    remaining = _remaining(quota)
    if remaining == 0:
        return _unavailable("Cuota agotada.")

    family, effort, reason = _profile(
        slot, recommendation, system, _read(payload), worker
    )
    if images:
        family = "terra"
        effort = "medium" if effort == "low" else effort
        reason += " con visión"

    # El servidor reserva el 30 % en cada ventana. Ahorrar también al acercarse
    # a esa reserva, sin relajar nunca la necesidad de visión.
    limit = len(_EFFORTS)
    if slot.get("reserved") or remaining <= 30:
        limit = 1
        family = "terra" if images else "luna"
        reason += " · unidad reservada" if slot.get("reserved") else " · cuota baja"
    elif remaining <= 40:
        limit = 2
        if family == "astra":
            family = "sol"
        reason += " · ahorro de cuota"

    target = min(_EFFORTS.index(effort), limit - 1)
    preferred = _FAMILIES[family]
    candidates = []
    for model in models:
        if not isinstance(model, dict):
            continue
        slug, levels = model.get("slug"), model.get("efforts")
        if (
            not isinstance(slug, str)
            or not slug.strip()
            or not isinstance(levels, (list, tuple))
        ):
            continue
        if images and not _vision(model):
            continue
        suffix = slug.rsplit("-", 1)[-1]
        priority = preferred.index(suffix) if suffix in preferred else len(preferred)
        for rank, level in enumerate(_EFFORTS[:limit]):
            if level not in levels:
                continue
            # A igual distancia preferir el esfuerzo inferior. El supervisor
            # desempata entre versiones y el catálogo conserva el orden final.
            score = (
                abs(rank - target),
                rank,
                priority,
                slug != recommendation.get("model"),
            )
            candidates.append((score, slug, level))

    if not candidates:
        detail = "visión y esfuerzo" if images else "esfuerzo"
        return _unavailable(
            f"No hay un modelo compatible con los requisitos de {detail}."
        )
    _, slug, level = min(candidates, key=lambda item: item[0])
    return {"model": slug, "effort": level, "reason": reason + "."}
