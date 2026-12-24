"""Local art direction and bounded, ephemeral image comparisons."""

import io
import re

from PIL import Image

TAGS = (
    "minimalista",
    "editorial",
    "industrial",
    "retro",
    "monocromo",
    "oscuro",
    "claro",
    "compacto",
    "redondeado",
    "modular",
    "hexagonal",
    "capas",
    "microservicios",
    "monolito",
    "mvc",
    "mvvm",
    "solid",
)


def preferences(text):
    return [
        t
        for t in TAGS
        if re.search(r"\b" + t + r"\b", text, re.IGNORECASE)
        and not re.search(
            r"(?:evita|sin|no quiero|no uses)\s+(?:\w+\s+){0,3}" + t,
            text,
            re.IGNORECASE,
        )
    ]


def palette(raw):
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.width * im.height > 12000000:
                return []
            im.thumbnail((128, 128))
            colors = im.convert("RGB").quantize(colors=6).convert("RGB").getcolors(256)
            return [
                f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"
                for _, rgb in sorted(colors, reverse=True)[:5]
            ]
    except (ValueError, TypeError, OSError, Image.DecompressionBombError):
        return []


def brief(text, images, learned):
    colors = list(dict.fromkeys(re.findall(r"#[0-9a-fA-F]{6}\b", text)))[:6]
    if not colors and images:
        colors = palette((images[0] or {}).get("content"))
    return {
        "palette": colors,
        "style": preferences(text) or learned[:3],
        "directions": [
            "Jerarquía tipográfica, espacio amplio y movimiento sutil",
            "Retícula compacta, contraste y navegación directa",
        ],
    }


DIRECTION = """Dirección visual. Analiza las referencias disponibles y compara dos propuestas de composición.
Elige la más fiel al encargo. Explica la propuesta elegida en el objetivo, con tipografía, color,
espaciado, puntos de adaptación y movimiento. Las sugerencias históricas son opcionales.
Pide al ejecutor revisar capturas en móvil y escritorio, legibilidad y estados interactivos."""


def compare(frame, palette, design):
    ref = design.get("palette") or []

    def near(a, b):
        return (
            sum((int(a[i : i + 2], 16) - int(b[i : i + 2], 16)) ** 2 for i in (1, 3, 5))
            < 45**2
        )

    matches = sum(any(near(color, p) for p in palette) for color in ref)
    text = f"Captura {frame['width']} px · colores dominantes {', '.join(palette[:3])}"
    if ref:
        text += f" · {matches}/{len(ref)} tonos de referencia entre los dominantes"
    if frame["tiny"]:
        text += f" · {frame['tiny']} textos menores de 11 px"
    return text
