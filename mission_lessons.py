"""Project-scoped recommendations derived from mission verification signals."""

import re
import time
from pathlib import PurePosixPath

import db

_PREFIX = "mission-lesson-v1:"
_LIMIT = 24
_CHECKS = {
    "python": "compilación de Python",
    "javascript": "sintaxis de JavaScript",
    "json": "lectura estricta de JSON",
    "visual": "revisión visual",
    "tests": "pruebas del proyecto",
}
_SUFFIXES = {
    ".py": "python",
    ".js": "javascript",
    ".cjs": "javascript",
    ".mjs": "javascript",
    ".json": "json",
    ".html": "visual",
    ".htm": "visual",
    ".css": "visual",
}
_CHECK_ALIASES = {
    **{topic: topic for topic in _CHECKS},
    "swarm · 4 pantallas": "visual",
    "pytest": "tests",
    "unittest": "tests",
    "node --test": "tests",
    "node --check": "javascript",
}
_GUIDANCE = {
    "python": (
        "Compila los módulos Python modificados antes de ejecutar sus pruebas.",
        "Aísla el error de sintaxis compilando el módulo Python afectado y repite la compilación tras corregirlo.",
    ),
    "javascript": (
        "Ejecuta node --check sobre los scripts JavaScript modificados antes de probar sus flujos.",
        "Ejecuta node --check en el script JavaScript afectado, corrige el primer error y repite la comprobación.",
    ),
    "json": (
        "Abre cada JSON modificado con un analizador estricto y comprueba la estructura esperada por su consumidor.",
        "Analiza el JSON afectado con un lector estricto y revisa comillas y separadores en la posición del error.",
    ),
    "visual": (
        "Comprueba los controles, el desbordamiento horizontal y la consola en móvil y escritorio.",
        "Reproduce el fallo visual en el tamaño de pantalla afectado y vuelve a revisar los controles y la consola.",
    ),
    "tests": (
        "Ejecuta primero las pruebas del comportamiento modificado y luego la suite de regresión del proyecto.",
        "Reejecuta la prueba de regresión afectada tras corregir el comportamiento y después amplía la cobertura de la comprobación a la suite.",
    ),
}
_TOPICS = {
    "python": r"\b(?:python|fastapi|django|flask)\b|\.py\b",
    "javascript": r"\b(?:javascript|js|node(?:js)?|frontend)\b|\.[cm]?js\b",
    "json": r"\bjson\b",
    "visual": r"\b(?:visual|html?|css|interfaz|ui|frontend|m[oó]vil|navegador)\b",
    "tests": r"\b(?:pruebas?|tests?|pytest|unittest|regresi[oó]n)\b|\btest_\w+|\.test\.",
}
_REPAIR = re.compile(
    r"\b(?:corrig\w*|correg\w*|repar\w*|fall\w*|error\w*|fix\w*|bug\w*)\b",
    re.IGNORECASE,
)
_OBSERVATIONS = re.compile(r"\nObservaciones: ([1-9][0-9]{0,8})\Z")
_SELECT = """SELECT id, body, created_at FROM odyssey_items
             WHERE project_id = ? AND kind = 'memory' AND id GLOB ?"""


def _file_topics(changes):
    topics = set()
    for change in changes:
        path = PurePosixPath(change.replace("\\", "/").casefold())
        if topic := _SUFFIXES.get(path.suffix):
            topics.add(topic)
        if {"tests", "__tests__"}.intersection(path.parts) or re.search(
            r"^test_|_test\.py$|\.(?:test|spec)\.[cm]?js$", path.name
        ):
            topics.add("tests")
    return topics


def _passed_checks(checks):
    passed = set()
    for check in checks:
        label = check.strip().casefold()
        if topic := _CHECK_ALIASES.get(label):
            passed.add(topic)
        elif re.fullmatch(r"prueba [1-9][0-9]*", label):
            passed.add("tests")
        elif re.fullmatch(r"(?:[^/\s:]+/)*[^/\r\n:]+\.html?", label):
            # Visual verification can return the relative path of an audited page.
            passed.add("visual")
    return tuple(sorted(passed))


def _recommendation(topic, mode, passed):
    message = _GUIDANCE[topic][mode == "repair"]
    label = "Corrección verificada" if mode == "repair" else "Buena práctica"
    if len(passed) > 1:
        combination = " + ".join(_CHECKS[check] for check in passed)
        message += f" Repite esta combinación cuando corresponda: {combination}."
    return f"{label}. {message}"


def _decode(item_id):
    fields = item_id[len(_PREFIX) :].split(":")
    if len(fields) != 3:
        return None
    topic, mode, checks = fields
    passed = tuple(checks.split("+")) if checks else ()
    if (
        topic in _GUIDANCE
        and mode in {"repair", "practice"}
        and all(check in _CHECKS for check in passed)
        and passed == tuple(sorted(set(passed)))
        and (mode == "repair" or topic in passed)
    ):
        return topic, mode, passed
    return None


def _count(body):
    match = _OBSERVATIONS.search(body)
    return int(match[1]) if match else 0


def remember(
    pid: str,
    categories: list[str],
    changes: list[str],
    checks: list[str],
    repaired: bool,
) -> None:
    """Record an observation using only canonical topics and passed check labels."""
    failed = {category.strip().casefold() for category in categories} & _GUIDANCE.keys()
    repairs = failed if repaired else set()
    passed = tuple(
        check for check in _passed_checks(checks) if repaired or check not in failed
    )
    changed = _file_topics(changes)
    # A successful check can describe a complementary test or audit of the changes.
    practices = set(passed)
    if changed:
        practices &= changed | {"tests", "visual"}
    topics = repairs | practices
    if not topics:
        return

    with db._conn() as con:
        con.execute("BEGIN IMMEDIATE")
        rows = con.execute(_SELECT, (pid, _PREFIX + "*")).fetchall()
        owned = {
            row["id"]: (_count(row["body"]), row["created_at"])
            for row in rows
            if _decode(row["id"]) is not None
        }
        now = time.time()
        for topic in sorted(topics):
            mode = "repair" if topic in repairs else "practice"
            item_id = f"{_PREFIX}{topic}:{mode}:{'+'.join(passed)}"
            count = min(owned.get(item_id, (0, 0))[0] + 1, 999_999_999)
            body = f"{_recommendation(topic, mode, passed)}\nObservaciones: {count}"
            result = con.execute(
                """INSERT INTO odyssey_items(project_id, id, kind, title, body, created_at)
                   VALUES (?, ?, 'memory', ?, ?, ?)
                   ON CONFLICT(project_id, id) DO UPDATE SET
                       body = excluded.body, created_at = excluded.created_at
                   WHERE odyssey_items.kind = 'memory'""",
                (pid, item_id, f"Lección de misión · {topic}", body, now),
            )
            if result.rowcount:
                owned[item_id] = count, now

        ranked = sorted(
            owned, key=lambda item_id: (*owned[item_id], item_id), reverse=True
        )
        con.executemany(
            "DELETE FROM odyssey_items WHERE project_id = ? AND kind = 'memory' AND id = ?",
            [(pid, item_id) for item_id in ranked[_LIMIT:]],
        )


def recall(pid: str, instruction: str) -> list[str]:
    """Rank pertinent patterns and render recommendations from the local catalog."""
    topics = {
        topic
        for topic, pattern in _TOPICS.items()
        if re.search(pattern, instruction, re.IGNORECASE)
    }
    if not topics:
        return []
    repairing = bool(_REPAIR.search(instruction))
    with db._conn() as con:
        rows = con.execute(_SELECT, (pid, _PREFIX + "*")).fetchall()

    ranked = []
    for row in rows:
        if (lesson := _decode(row["id"])) is None:
            continue
        topic, mode, passed = lesson
        direct = topic in topics
        related = topic in {"visual", "tests"} and topics.intersection(passed)
        count = _count(row["body"])
        if count and (direct or related):
            score = (direct, repairing and mode == "repair", count, row["created_at"])
            ranked.append((score, lesson))

    result = []
    seen = set()
    for _, (topic, mode, passed) in sorted(ranked, reverse=True):
        if (topic, mode) not in seen:
            result.append(_recommendation(topic, mode, passed))
            seen.add((topic, mode))
    return result[:5]
