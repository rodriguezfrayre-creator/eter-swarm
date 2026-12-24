import pytest

import admin_ops
import hierarchy


def test_admin():
    f = hierarchy.new_flow()
    f["allow_write"] = True
    t = {"instruction": 'ADMIN ["pacman","-R","ollama"]', "role": "Worker"}
    before = hierarchy.plan_fingerprint(f)
    with pytest.raises(RuntimeError):
        admin_ops.command(t, f)
    f["allow_admin"] = True
    assert before != hierarchy.plan_fingerprint(f)
    assert admin_ops.command(t, f)[0] == "/usr/bin/pacman"
    for cmd in ['["bash","-c","id"]','["pacman","-R","--root"]','["pacman","-S","pkg"]']:
        with pytest.raises(RuntimeError):
            admin_ops.command(dict(t,instruction="ADMIN "+cmd), f)


def test_terminal_revalidates():
    admin_ops.check_terminal_action(["/usr/bin/pacman","-R","--noconfirm","--","ollama"])
    with pytest.raises(ValueError):
        admin_ops.check_terminal_action(["/tmp/systemctl","stop","ollama.service"])


def test_terminal_result(tmp_path, monkeypatch):
    import asyncio
    import json
    async def mock_desktop(argv):
        await asyncio.sleep(10)
    # AF_UNIX limits the encoded address even in a deep pytest workspace.
    from pathlib import Path
    monkeypatch.chdir(tmp_path)
    sock = Path("admin.sock")
    assert sock.resolve().is_relative_to(tmp_path)
    monkeypatch.setattr(admin_ops, "endpoint", lambda: sock)
    monkeypatch.setattr(admin_ops, "desktop", mock_desktop)
    async def check():
        argv = ["/usr/bin/systemctl", "stop", "ollama.service"]
        for reply, status in [(b"ok\n","DONE"),(b"failed\n","BLOCKED")]:
            job = asyncio.create_task(admin_ops.execute(argv))
            for _ in range(100):
                await asyncio.sleep(.005)
                if sock.exists():
                    break
            reader, writer = await asyncio.open_unix_connection(str(sock))
            assert json.loads(await reader.readline()) == argv
            assert sock.stat().st_mode & 0o777 == 0o600
            writer.write(reply)
            await writer.drain()
            assert (await job)["status"] == status
            writer.close()
            await writer.wait_closed()
            assert not sock.exists()
        job = asyncio.create_task(admin_ops.execute(argv))
        await asyncio.sleep(.05)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        assert not sock.exists()
    asyncio.run(asyncio.wait_for(check(),3))


def test_probe_is_exact_and_requires_approval():
    t = {"instruction": 'ADMIN ["id","-u"]', "role": "Worker"}
    for f in ({}, {"allow_admin":True,"allow_write":False}):
        with pytest.raises(RuntimeError):
            admin_ops.command(t, f)
    f = {"allow_write": True,"allow_admin": True}
    argv = admin_ops.command(t, f)
    assert argv == ["/usr/bin/id","-u"]
    admin_ops.check_terminal_action(argv)
    for bad in ('["id","-u","root"]','["id","-g"]','["id","-u; true"]'):
        with pytest.raises(RuntimeError):
            admin_ops.command(dict(t,instruction='ADMIN '+bad), f)


def test_command_success_alone_is_not_uid_evidence(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    monkeypatch.setattr(admin_ops, "request", AsyncMock(return_value=0))
    result = asyncio.run(admin_ops.execute(["/usr/bin/id", "-u"]))
    assert not result.get("verified_mobile_probe")
    assert "root" not in result["output"]
