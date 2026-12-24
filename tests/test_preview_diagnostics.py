"""Preview failure handling without sockets or personal configuration."""
import asyncio
import shlex
import sys
from unittest.mock import Mock

import pytest

import preview_ops
import server


def test_invalid_request_preserves_existing_preview(tmp_path):
    manager = preview_ops.PreviewManager()
    manager.stop = Mock()
    for slot, cwd in [(0, str(tmp_path)), (7, str(tmp_path)), (True, str(tmp_path)),
                      (1, str(tmp_path / 'missing'))]:
        with pytest.raises(ValueError):
            manager.start(slot, cwd)
    manager.stop.assert_not_called()


def test_failed_child_reports_stderr(tmp_path):
    manager = preview_ops.PreviewManager()
    command = shlex.join([sys.executable, '-c',
                          'import sys; sys.stderr.write("bind denied\\n"); sys.exit(23)'])
    with pytest.raises(RuntimeError, match=r'exit=23.*bind denied'):
        manager.start(1, str(tmp_path), command)
    assert manager.status_all() == {}


def test_preview_api_translates_launch_failure(monkeypatch):
    monkeypatch.setattr(server.hub.previews, 'start', Mock(side_effect=RuntimeError('bind denied')))
    async def scenario():
        with pytest.raises(server.HTTPException) as failure:
            await server.api_preview_start(1)
        assert failure.value.status_code == 503
        assert failure.value.detail == 'bind denied'
    asyncio.run(scenario())


def test_websocket_disconnect_cleans_writer(monkeypatch):
    class Socket:
        async def accept(self):
            pass
        async def send_text(self, text):
            await asyncio.Event().wait()
        async def receive_text(self):
            raise server.WebSocketDisconnect()
    monkeypatch.setattr(server.hub, 'snapshot', dict)
    async def scenario():
        socket = Socket()
        await asyncio.wait_for(server.websocket_endpoint(socket), 1)
        assert socket not in server.hub.clients
        assert len(asyncio.all_tasks()) == 1
    asyncio.run(scenario())


def test_shutdown_failure_still_stops_previews(monkeypatch):
    from unittest.mock import AsyncMock
    monkeypatch.setattr(server.db, 'recover_interrupted', Mock())
    monkeypatch.setattr(server.opencode_ops, 'read_opencode_go_usage', Mock())
    monkeypatch.setattr(server.fairy_ops, 'start', Mock())
    monkeypatch.setattr(server.hub.coordinator, 'recover', Mock())
    monkeypatch.setattr(server.hub, 'refresh_auth', AsyncMock())
    monkeypatch.setattr(server.hub.coordinator, 'shutdown',
                        AsyncMock(side_effect=RuntimeError('shutdown interrupted')))
    stop = Mock()
    monkeypatch.setattr(server.hub.previews, 'stop_all', stop)
    async def scenario():
        with pytest.raises(RuntimeError, match='shutdown interrupted'):
            async with server.lifespan(server.app):
                pass
    asyncio.run(scenario())
    stop.assert_called_once()
