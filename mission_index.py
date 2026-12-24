"""Small content-addressed symbol cache shared only within a project."""

import hashlib
import re
import threading
from collections import OrderedDict
from pathlib import Path

_cache = OrderedDict()
_lock = threading.Lock()
_SYMBOLS = re.compile(
    rb"(?m)^[ \t]*(?:(?:export|async|public|static|default)[ \t]+)*(?:function|class|def|interface|enum|struct|fn|func)[ \t]+([a-zA-Z_]\w{1,63})"
)


def observe(project, name, data):
    if len(data) > 512 * 1024 or Path(name).suffix not in (
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".mjs",
        ".qml",
        ".go",
        ".rs",
        ".jsx",
    ):
        return ()
    key = (str(project), name, hashlib.sha256(data).digest())
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    # Names only. Bound the work per file even for generated bundles.
    names = tuple(match.group(1).decode() for match in _SYMBOLS.finditer(data[:32768]))[
        :32
    ]
    with _lock:
        _cache[key] = names
        while len(_cache) > 1024:
            _cache.popitem(last=False)
    return names


def candidates(index, text):
    from mission_strategy import index as rank

    found = rank(index, text)
    words = {w.casefold() for w in re.findall(r"[\w]{3,}", text)}
    symbols = {
        p: [n for n in names if n.casefold() in words]
        for p, names in index.items()
        if names
    }
    matches = [(p, names[:4]) for p, names in symbols.items() if names][:8]
    return {"paths": found, "symbols": matches} if found or matches else None
