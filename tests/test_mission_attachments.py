"""HTTP, transaction and unit access checks for Studio attachments."""
import asyncio
import json
import sqlite3
import uuid
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest

import attachments
import db
import hierarchy
import server


def key():
    return uuid.uuid4().hex


async def request(method, url, *, cookie="", headers=None, body=b""):
    url = urlsplit(url)
    sent = []
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body}
        await asyncio.Future()

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                 "http_version": "1.1", "method": method, "scheme": "http", "path": url.path,
                 "query_string": url.query.encode(), "server": ("localhost", 7700), "root_path": "",
                 "headers": [(k.encode(), v.encode()) for k, v in {
                     "host": "localhost:7700", "cookie": cookie, **(headers or {})
                 }.items()]}
    async with asyncio.timeout(5):
        await server.app(scope, receive, send)
    return sent[0]["status"], dict(sent[0]["headers"]), b"".join(m.get("body", b"") for m in sent[1:])


async def session():
    status, headers, body = await request(
        "POST", "/api/chat/attachment-session", headers={"x-swarm-session": "studio"}
    )
    assert status == 200
    assert b"HttpOnly" in headers[b"set-cookie"]
    assert json.loads(body) == attachments.policy()
    return headers[b"set-cookie"].decode().split(";", 1)[0]


def upload_url(upload_key):
    return "/api/chat/attachments/" + upload_key + "?project_id=p"


async def upload(cookie, upload_key, name, data):
    return await request("PUT", upload_url(upload_key), cookie=cookie, body=data,
                         headers={"x-file-name": name, "content-type": "application/octet-stream"})


async def send_chat(cookie, **payload):
    return await request("POST", "/api/chat", cookie=cookie,
                         headers={"content-type": "application/json"},
                         body=json.dumps({"project_id": "p", **payload}).encode())


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "studio.sqlite")
    db.init_db()
    project = db.upsert_project({"id": "p", "name": "Studio", "cwd": str(tmp_path)})
    async def broadcast(_data):
        pass

    hub = SimpleNamespace(active_project=lambda: project, clients=set(), broadcast=broadcast)
    studio = SimpleNamespace(calls=[], project=project)

    async def roster():
        return {1: "Leader", 3: "Backend", 4: "Critic"}

    async def invoke(**kwargs):
        studio.calls.append(kwargs)
        payload = json.loads(kwargs["payload"])
        if kwargs["worker"]:
            assert kwargs["sid"] == 3
            studio.files = {item["name"]: item["content"] for item in kwargs.get("mission_files", [])}
            if studio.files:
                token, grant = next(iter(hub.coordinator.attachment_grants.items()))
                mission_id = grant[1]
                for item in kwargs["mission_files"]:
                    route = f"/api/missions/{mission_id}/attachments/{item['id']}"
                    assert (await request("GET", route))[0] == 401
                    assert (await request("GET", route, headers={"authorization": "Bearer unknown"}))[0] == 403
                    hub.coordinator.attachment_grants["other-unit"] = (*grant[:3], 7)
                    try:
                        assert (await request("GET", route, headers={"authorization": "Bearer other-unit"}))[0] == 403
                    finally:
                        hub.coordinator.attachment_grants.pop("other-unit")
                    status, _, raw = await request("GET", route, headers={"authorization": f"Bearer {token}"})
                    assert (status, raw) == (200, item["content"])
                    studio.route = route
                    studio.token = token
            return json.dumps({"status": "DONE", "summary": "Leídos", "output": "OK", "error_detail": None})
        if kwargs["sid"] == 4:
            return "APROBADO_SIN_CAMBIOS"
        if payload["phase"] == "COMPLETED":
            return "Listo"
        return json.dumps({"plan_id": payload["plan_id"], "objective": "Leer adjuntos", "tasks": [
            {"task_id": "read", "role": "Backend", "instruction": "Leer los adjuntos.",
                 "dependencies": [], "status": "pending", "output": None}
        ]})

    studio.hub = hub
    studio.coordinator = hub.coordinator = hierarchy.Coordinator(hub, roster, invoke)
    monkeypatch.setattr(server, "hub", hub)
    return studio


def test_mission_upload_retry_lost_send_response_and_download(studio):
    archive = BytesIO()
    with ZipFile(archive, "w") as zip_file:
        zip_file.writestr("carpeta/ejemplo.txt", "Contenido dentro del ZIP")
    files = {"muestra.zip": archive.getvalue(), "notas.txt": "Información intacta\r\n".encode()}

    async def exercise():
        owner, stranger = await session(), await session()
        ids = []
        for name, content in files.items():
            upload_key = key()
            status, _, original = await upload(owner, upload_key, name, content)
            assert status == 200, original
            assert (await upload(owner, upload_key, name, content))[2] == original
            ids.append(json.loads(original)["id"])
        payload = {"message": "Lee estos adjuntos", "attachment_ids": ids, "send_key": key()}
        assert (await send_chat(stranger, **payload))[0] == 403
        assert not studio.calls and not db.list_chat_messages("p")

        status, _, first = await send_chat(owner, **payload)
        assert status == 200
        if "p" in studio.coordinator.jobs:
            await studio.coordinator.jobs["p"]
        state = studio.coordinator.view("p")
        mission_id = state["plan"]["plan_id"]
        assert len(db.mission_attachments("p", mission_id)) == 2
        assert (await send_chat(owner, **payload))[2] == first
        assert (await send_chat(owner, **dict(payload, message="otro")))[0] == 409
        assert len([m for m in db.list_chat_messages("p") if m["role"] == "user"]) == 1

        studio.coordinator = studio.hub.coordinator = hierarchy.Coordinator(
            studio.hub, studio.coordinator.roster, studio.coordinator.invoke
        )
        studio.coordinator.recover()
        assert (await send_chat(owner, **payload))[2] == first
        assert db.cleanup_attachments(float("inf")) == 0
        assert (await request("DELETE", upload_url(upload_key), cookie=owner))[0] == 200
        assert len(db.mission_attachments("p", mission_id)) == 2
        for file_id, content in zip(ids, files.values()):
            route = f"/api/chat/attachments/{file_id}/file"
            assert (await request("GET", route, cookie=stranger))[0] == 404
            assert (await request("GET", route, cookie=owner))[2] == content
        status, _, body = await send_chat(owner, message="Apruebo", action="approve",
                                          plan_id=mission_id, revision=state["revision"], send_key=key())
        assert status == 200, body
        if "p" in studio.coordinator.jobs:
            await studio.coordinator.jobs["p"]
        assert studio.coordinator.view("p")["state"] == "COMPLETED"
        assert studio.files == files
        assert (await request("GET", studio.route, headers={"authorization": f"Bearer {studio.token}"}))[0] == 403

    asyncio.run(exercise())


def test_failed_binding_rolls_back_and_keeps_temporaries_for_retry(studio):
    async def exercise():
        owner = await session()
        ids = [json.loads((await upload(owner, key(), name, b"texto"))[2])["id"]
               for name in ("primero.txt", "segundo.txt")]
        with sqlite3.connect(db.DB_PATH) as con:
            con.execute(f"""CREATE TRIGGER fail_link BEFORE UPDATE OF mission_id ON attachments
                            WHEN NEW.id='{ids[1]}' BEGIN SELECT RAISE(ABORT, 'test'); END""")
        payload = {"message": "Vincula dos archivos", "attachment_ids": ids, "send_key": key()}
        with pytest.raises(sqlite3.IntegrityError, match="test"):
            await send_chat(owner, **payload)
        assert not studio.coordinator.jobs and not studio.calls
        assert not db.list_chat_messages("p") and db.read_flow("p") is None
        with sqlite3.connect(db.DB_PATH) as con:
            assert con.execute("SELECT count(*) FROM attachments WHERE message_id IS NULL").fetchone()[0] == 2
            con.execute("DROP TRIGGER fail_link")
        assert (await send_chat(owner, **payload))[0] == 200
        if "p" in studio.coordinator.jobs:
            await studio.coordinator.jobs["p"]
        assert len(db.mission_attachments("p", studio.coordinator.view("p")["plan"]["plan_id"])) == 2

    asyncio.run(exercise())


def test_formats_limits_retirement_expiry_and_send_without_attachments(studio, monkeypatch):
    async def exercise():
        owner, stranger = await session(), await session()
        assert (await upload("", key(), "test.txt", b"texto"))[0] == 401
        assert (await upload(owner, key(), "test.exe", b"texto"))[0] == 415
        assert (await upload(owner, key(), "test.zip", b"texto"))[0] == 415
        assert (await upload(owner, key(), "test.txt", b"binary\x00"))[0] == 415
        assert (await upload(owner, key(), "test.png", b"\x89PNG\r\n\x1a\n"))[0] == 200
        monkeypatch.setattr(attachments, "MAX_BYTES", 5)
        assert (await upload(owner, key(), "test.txt", b"a" * 6))[0] == 413
        assert (await send_chat(owner, message="Muchos", send_key=key(), attachment_ids=[key()] * 9))[0] == 422
        upload_key = key()
        _, _, raw = await upload(owner, upload_key, "remove.txt", b"texto")
        file_id = json.loads(raw)["id"]
        assert (await request("DELETE", upload_url(upload_key), cookie=stranger))[0] == 200
        assert json.loads((await upload(owner, upload_key, "remove.txt", b"texto"))[2])["id"] == file_id
        assert (await request("DELETE", upload_url(upload_key), cookie=owner))[0] == 200
        assert (await send_chat(owner, message="Retirado", attachment_ids=[file_id], send_key=key()))[0] == 403
        assert (await upload(owner, key(), "expire.txt", b"texto"))[0] == 200
        assert db.cleanup_attachments(float("inf")) == 2
        assert (await send_chat("", message="Mensaje sin archivos"))[0] == 200
        if "p" in studio.coordinator.jobs:
            await studio.coordinator.jobs["p"]
        assert studio.coordinator.view("p")["state"] == "WAITING_APPROVAL"

    asyncio.run(exercise())


def test_chat_analyzes_image_and_text_without_execution(studio):
    from PIL import Image

    import odyssey_store

    out = BytesIO()
    Image.new("RGB", (720, 360), "navy").save(out, "PNG")

    async def invoke(**args):
        studio.calls.append(args)
        return "Vista comprobada"

    studio.coordinator.invoke = invoke

    async def exercise():
        owner, other = await session(), await session()
        ids = []
        for name, data in [("Foto.png", out.getvalue()), ("nota.md", b"# Nota adjunta")]:
            status, _, raw = await upload(owner, key(), name, data)
            assert status == 200
            ids.append(json.loads(raw)["id"])
        url = "/api/chat/attachments/" + ids[0] + "/preview"
        assert (await request("GET", url, cookie=owner))[0] == 404
        payload = {"message": "Muéstrame", "mode": "chat", "send_key": key(), "attachment_ids": ids}
        assert (await send_chat(other, **payload))[0] == 403
        assert (await send_chat(owner, **payload))[0] == 200
        await studio.coordinator.jobs["p"]
        assert studio.coordinator.view("p")["state"] == "IDLE"
        assert len(studio.calls) == 1
        call = studio.calls[0]
        assert not call["worker"] and not call["allow_write"] and not call.get("allow_network")
        assert len(call["planning_images"]) == 1
        assert call["planning_images"][0]["content"].startswith(b"\xff\xd8")
        assert json.loads(call["payload"])["attachments"][1]["text"] == "# Nota adjunta"
        assert (await request("GET", url, cookie=other))[0] == 404
        assert (await request("GET", url))[0] == 401
        code, headers, data = await request("GET", url + "?small=true", cookie=owner)
        assert code == 200 and headers[b"content-type"] == b"image/jpeg"
        assert Image.open(BytesIO(data)).size == (512, 256)
        assert (await request("GET", url.replace(ids[0], ids[1]), cookie=owner))[0] == 404
        assert (await send_chat(owner, **payload))[0] == 200 and len(studio.calls) == 1
        odyssey_store.create("p", "Prueba")
        assert (await request("GET", url, cookie=owner))[0] == 404

    asyncio.run(exercise())


def test_generated_image_preview_cannot_serve_active_content(studio):
    from PIL import Image

    stream = BytesIO()
    Image.new("RGB", (120, 90)).save(stream, "WEBP")
    result = db.add_chat_message(
        {"id": key(), "project_id": "p", "role": "leader", "content": "Entregas"},
        deliveries=[{"name": "Imagen.webp", "content": stream.getvalue()},
                    {"name": "invalida.jpg", "content": b"<html>invalid</html>"},
                    {"name": "demo.html", "content": b"<html>example</html>"}],
    )

    async def exercise():
        for file, expected in zip(result["deliveries"], (200, 415, 404), strict=True):
            code, headers, data = await request("GET", f"/api/chat/deliveries/{file['id']}/preview")
            assert code == expected
            if code == 200:
                assert headers[b"content-type"] == b"image/jpeg"
                assert Image.open(BytesIO(data)).size == (120, 90)

    asyncio.run(exercise())
