"""Isolate application state before pytest collects modules importing server."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from _isolation import isolate_application


def pytest_configure(config):
    sandbox = TemporaryDirectory(prefix="eter-swarm-tests-")
    patch = pytest.MonkeyPatch()
    config.add_cleanup(sandbox.cleanup)
    config.add_cleanup(patch.undo)
    if config.option.basetemp is None:
        config.option.basetemp = str(Path(sandbox.name) / "pytest")
    isolate_application(Path(sandbox.name), patch)


@pytest.fixture
def system_program_fixture(monkeypatch):
    """Exercise the argument/browser contracts even inside a rootless user namespace.

    On the host, always exercise the real executable identity checks. Under
    bubblewrap, first assert the real guard rejects unmapped root, then supply
    identity metadata just for these two non-executing test programs.
    """
    import admin_program
    if Path("/usr/bin").stat().st_uid != 65534:
        return
    original = admin_program._identity
    fixed = {}
    for name in ("/usr/bin/printf", "/usr/bin/true"):
        with pytest.raises(RuntimeError, match="protegida"):
            original(name)
        path = Path(name)
        st = path.stat()
        fixed[name] = (str(path.resolve()), st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns)

    def identity(name):
        return fixed[name] if name in fixed else original(name)

    monkeypatch.setattr(admin_program, "_identity", identity)
