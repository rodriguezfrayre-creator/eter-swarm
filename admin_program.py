"""A literal installed program for a single, explicitly authorized plan step."""
import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path

PREFIX = "ADMIN_EXEC "


def _identity(filename):
    """Reject programs and lookup directories under the control of a Worker."""
    path = Path(filename)
    if not path.is_absolute() or str(path) != filename or ".." in path.parts or filename.startswith("//"):
        raise RuntimeError("Indica la ruta absoluta del programa instalado.")
    try:
        target = path.resolve(strict=True)
        for directory in {*path.parents, *target.parents}:
            info = directory.stat()
            if info.st_uid or info.st_mode & 0o022 or os.access(directory, os.W_OK):
                raise RuntimeError("La carpeta del ejecutable debe estar protegida por el sistema.")
        info = target.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o022
                or not info.st_mode & 0o111 or os.access(target, os.W_OK)):
            raise RuntimeError("Selecciona un ejecutable instalado y protegido por Linux.")
        return (str(target), info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns)
    except (OSError, ValueError, RuntimeError) as err:
        if type(err) is RuntimeError:
            raise
        raise RuntimeError("No se pudo verificar el programa de administración.") from err


def validate(argv):
    if (not isinstance(argv, list) or not 1 <= len(argv) <= 128
            or any(not isinstance(a, str) or not a.isprintable() for a in argv)):
        raise RuntimeError("Cada argumento debe ser texto visible en una sola línea.")
    _identity(argv[0])
    return argv


@dataclass(frozen=True)
class Program:
    argv: tuple
    identity: tuple
    network: bool
    plan_id: str
    revision: int
    worker: str
    task_id: str

    @classmethod
    def from_plan(cls, argv, flow, task):
        plan = flow["plan"]
        if (not flow.get("allow_admin") or not flow.get("allow_write")
                or flow["state"] != "EXECUTING" or flow["approved"] != [plan["plan_id"], flow["revision"]]
                or task not in plan["tasks"] or not task["instruction"].startswith(PREFIX)
                or json.loads(task["instruction"][len(PREFIX):]) != argv):
            raise RuntimeError("La orden no coincide con la versión aprobada.")
        validate(argv)
        return cls(tuple(argv), _identity(argv[0]), bool(flow.get("allow_network")),
                   plan["plan_id"], flow["revision"], task["role"], task["task_id"])

    def digest(self):
        return hashlib.sha256(json.dumps(vars(self), sort_keys=True).encode()).hexdigest()

    def invocation(self):
        if _identity(self.argv[0]) != self.identity:
            raise RuntimeError("Cambió el programa durante la autorización. Revisa el plan.")
        # A transient unit receives neither the authentication pipe nor a terminal.
        # Arguments are passed verbatim, with systemd environment expansion disabled.
        options = ["/usr/bin/systemd-run", "--quiet", "--wait", "--collect", "--service-type=exec",
                   "--expand-environment=no", "--working-directory=/", "--description=Swarm",
                   "--property=StandardInput=null", "--property=StandardOutput=null",
                   "--property=StandardError=null", "--property=RuntimeMaxSec=600",
                   "--property=TimeoutStopSec=15"]
        if not self.network:
            options.append("--property=PrivateNetwork=yes")
        return [*options, "--", *self.argv]
