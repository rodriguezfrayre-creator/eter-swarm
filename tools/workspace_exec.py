"""Local MCP terminal for OpenCode. Spawned only for an approved editable worker."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def command(root, network, script, readonly=False):
    root = Path(root).resolve()
    if (
        root in (Path("/"), Path.home(), Path("/home"), Path("/tmp"))
        or not root.is_dir()
    ):
        raise ValueError("Selecciona la carpeta concreta del proyecto.")
    if not Path("/usr/bin/bwrap").exists():
        raise ValueError("Falta bubblewrap para aislar los comandos.")
    if not isinstance(script, str) or not script.strip() or len(script) > 32000:
        raise ValueError("Comando vacío o demasiado largo.")
    args = [
        "/usr/bin/bwrap",
        "--die-with-parent",
        "--new-session",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--ro-bind",
        "/etc",
        "/etc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/tmp/home",
    ]
    if not network:
        args += ["--unshare-net"]
    for path in ("/bin", "/sbin", "/lib", "/lib64"):
        p = Path(path)
        if p.is_symlink():
            args.extend(["--symlink", os.readlink(path), path])
        elif p.exists():
            args.extend(["--ro-bind", path, path])
    tools = Path.home() / ".local/share/eter-swarm-tools"
    for p in [
        tools,
        Path.home() / ".local/share/uv/python",
        Path("/run/systemd/resolve"),
    ]:
        if p.exists():
            args.extend(["--ro-bind", str(p), str(p)])
    args.extend(["--ro-bind" if readonly else "--bind", str(root), str(root), "--chdir", str(root)])
    for protected in (".git", ".codex", ".agents"):
        p = root / protected
        if p.exists() and not p.is_symlink():
            args.extend(["--ro-bind", str(p), str(p)])
    for k, v in {
        "PATH": f"{root}/.venv/bin:{tools}/bin:{tools}/node_modules/.bin:/usr/local/bin:/usr/bin:/bin",
        "NODE_PATH": str(tools / "node_modules"),
        "PLAYWRIGHT_BROWSERS_PATH": str(tools / "browsers"),
        "HOME": "/tmp/home",
        "LANG": "C.UTF-8",
        "CI": "1",
        "SWARM_TOOLS": str(tools),
    }.items():
        args.extend(["--setenv", k, v])
    return [*args, "--", "/bin/bash", "--noprofile", "--norc", "-c", script]


# Owned by one short-lived MCP process. Keep the last three large command
# outputs in anonymous files, never in the project or the agent's next turn.
_history = {}

def read_range(key, offset):
    if type(offset) is not int or offset<0 or type(key) is not str or key not in _history:
        raise ValueError("Salida no disponible. Usa una referencia de esta sesión.")
    return os.pread(_history[key].fileno(),6000,offset).decode(errors="replace")

def run(root, network, script, readonly=False):
    with tempfile.TemporaryFile() as out:
        p = subprocess.run(
            command(root, network, script, readonly=readonly), check=False,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            timeout=180,
        )
        size=out.tell()
        if size<=8000:
            out.seek(0)
            return p.returncode,out.read().decode(errors="replace")
        if len(_history)>=3:_history.pop(next(iter(_history))).close()
        key=os.urandom(6).hex()
        _history[key]=os.fdopen(os.dup(out.fileno()),"rb")
        note=f"\n[… {size} bytes en total. Usa exec con output_id={key} y offset en bytes para leer bloques de 6000. Se conservan las últimas tres salidas largas.]\n"
        return p.returncode, read_range(key,0)[:1500]+note+os.pread(out.fileno(),3500,size-3500).decode(errors="replace")


def dispatch(req, root, network, readonly=False):
    method = req.get("method")
    params = req.get("params", {})
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "workspace", "version": "1"},
        }
    if method == "tools/list":
        return {
            "tools": [
                {
                    "name": "exec",
                    "description": f"Run bash starting in the approved project: {Path(root).resolve()}. Use paths relative to this directory, not the Claude process temporary directory. Python, Node, npm, pytest and Playwright available.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"command": {"type": "string"}, "output_id":{"type":"string"}, "offset":{"type":"integer","minimum":0}},
                        "oneOf":[{"required":["command"]},{"required":["output_id","offset"]}],
                        "additionalProperties": False,
                    },
                }
            ]
        }
    if method == "tools/call" and params.get("name") == "exec":
        try:
            args=params["arguments"]
            if "output_id" in args:
                code,text=0,read_range(args["output_id"],args["offset"])
            else:
                code,text=run(root,network,args["command"],readonly=readonly)
        except (KeyError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            code, text = 1, str(exc)[:400]
        return {
            "isError": code != 0,
            "content": [{"type": "text", "text": f"Exit {code}\n{text}"}],
        }
    if method == "ping":
        return {}
    raise KeyError(method)


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            msg = json.loads(line)
            if "id" not in msg:
                continue
            reply = {"jsonrpc": "2.0", "id": msg["id"]}
            try:
                reply["result"] = dispatch(msg, sys.argv[1], sys.argv[2] == "network",
                                           readonly=len(sys.argv) > 3 and sys.argv[3] == "read-only")
            except KeyError:
                reply["error"] = {"code": -32601, "message": "Unknown method"}
            print(json.dumps(reply), flush=True)
        except (ValueError, TypeError):
            continue
