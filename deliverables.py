"""Captura de entregables desde un directorio de trabajo en Linux."""

import os
import re
import stat

_MAX_FILES = 8
_MAX_FILE = 20 * 1024 * 1024
_MAX_TOTAL = 40 * 1024 * 1024
_FOLDER = re.compile(r"entregas-[0-9a-f]{32}")
_NAME = re.compile(r"[\w -]+(?:\.[\w -]+)*")
_SECRET = re.compile(
    r"(?:^|[\W_])(?:credentials?|credenciales?|secrets?|secretos?|"
    r"passwords?|passwd|contraseñas?|tokens?|api[\W_]*keys?|"
    r"private[\W_]*keys?|id[\W_]*(?:rsa|ed25519)|env)(?:$|[\W_])",
    re.IGNORECASE,
)
_MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "html": "text/html",
    "htm": "text/html",
    "csv": "text/csv",
    "txt": "text/plain",
    "md": "text/markdown",
    "json": "application/json",
    "zip": "application/zip",
    "png": "image/png",
    "svg": "image/svg+xml",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
}
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK


def _read_file(directory: int, name: str, remaining: int) -> bytes:
    # O_PATH fija el inodo sin activar dispositivos ni abrir tuberías.
    entry = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        info = os.fstat(entry)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Archivo irregular o enlazado")
        limit = min(_MAX_FILE, remaining)
        if info.st_size > limit:
            raise ValueError("Límite de tamaño excedido")

        # El enlace de procfs apunta al inodo fijado, incluso si cambia su nombre.
        with open(f"/proc/self/fd/{entry}", "rb", opener=_open_nonblocking) as source:
            content = source.read(limit + 1)
            if len(content) > limit:
                raise ValueError("Límite de tamaño excedido")
            if os.fstat(source.fileno()).st_nlink != 1:
                raise ValueError("Archivo eliminado o enlazado")
            return content
    finally:
        os.close(entry)


def _open_nonblocking(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NONBLOCK)


def collect(cwd: str, folder: str) -> list[dict]:
    """Devuelve los archivos directos de una carpeta de entregas válida."""
    if not isinstance(folder, str) or not _FOLDER.fullmatch(folder):
        raise ValueError("Nombre de carpeta inválido")

    try:
        root = os.open(cwd, _DIR_FLAGS)
        try:
            try:
                directory = os.open(folder, _DIR_FLAGS, dir_fd=root)
            except FileNotFoundError:
                return []
        finally:
            os.close(root)

        try:
            remaining = _MAX_TOTAL
            files = []
            with os.scandir(directory) as entries:
                for entry in entries:
                    if len(files) == _MAX_FILES:
                        raise ValueError("Máximo de ocho archivos excedido")
                    name = entry.name
                    stem, dot, extension = name.rpartition(".")
                    media_type = _MEDIA.get(extension.lower())
                    if (
                        not dot or not media_type or not _NAME.fullmatch(name)
                        or not stem.strip(" -") or _SECRET.search(stem)
                    ):
                        raise ValueError("Nombre o extensión de archivo inválidos")
                    content = _read_file(directory, name, remaining)
                    files.append({"name": name, "media_type": media_type, "content": content})
                    remaining -= len(content)
            return sorted(files, key=lambda item: item["name"])
        finally:
            os.close(directory)
    except OSError as exc:
        raise ValueError("No se pudo abrir la carpeta o el archivo") from exc


def instructions(folder: str) -> str:
    return f"""
Si te piden entregar archivos al usuario, usa la terminal en el directorio actual para ejecutar
mkdir -p ./{folder}
Guarda directamente en esa subcarpeta SOLO los archivos finales solicitados. El Swarm los adjunta al chat
cuando respondes DONE. Si no piden archivos, no crees esa carpeta. Nunca incluyas credenciales,
enlaces simbólicos ni ficheros internos. Usa nombres sencillos con letras, números, espacios,
guiones y extensión. Máximo 8 archivos, 20 MiB cada uno y 40 MiB en total.
Formatos: {', '.join(_MEDIA)}. Puedes usar Python con python-docx para Word real .docx,
openpyxl para Excel, python-pptx para PowerPoint y reportlab para PDF. Para HTML standalone
integra estilos, scripts y recursos en un único .html que funcione sin conexión.
Verifica el resultado y menciona los nombres en output, sin inventar enlaces."""


def extend(deliveries: list, files: list) -> None:
    """Apply the same budget across parallel workers before adding their batch."""
    if len(deliveries) + len(files) > _MAX_FILES:
        raise ValueError("Máximo de ocho archivos por misión.")
    if sum(len(item["content"]) for item in deliveries + files) > _MAX_TOTAL:
        raise ValueError("Límite de 40 MiB por misión.")
    deliveries.extend(files)
