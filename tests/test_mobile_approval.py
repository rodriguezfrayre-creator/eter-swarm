"""Browser approval must never serve as a generic privileged command endpoint."""
import asyncio
import time
from collections import deque

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import mobile_approval as mobile


@pytest.fixture
def remote(monkeypatch, tmp_path):
    host = "only-this-host.trycloudflare.com"
    path = tmp_path/"host"
    path.write_text(host)
    monkeypatch.setattr(mobile, "_origin_file", path)
    monkeypatch.setattr(mobile, "_recent", deque())
    monkeypatch.setattr(mobile, "SUDO", "/usr/bin/false")
    def session(request):
        if not request.cookies.get("owner"):
            raise HTTPException(401)
        return request.cookies["owner"]
    app = FastAPI()
    mobile.register(app, session)
    client = TestClient(app)
    client.headers.update({"origin": "https://"+host, "x-swarm-admin": "1"})
    return client


def test_browser_bound_one_use(remote):
    route = "/api/chat/admin/"
    async def run():
        argv = ["/usr/bin/systemctl","restart","example-only.service"]
        remote.cookies.set("owner", "one")
        assert remote.post(route+"challenge").status_code == 409
        with mobile.browser("one"):
            async with mobile.offer("abc","T1",argv) as item:
                assert mobile.pending("abc") and not mobile.pending("other")
                assert mobile.current(argv[:-1]) is None
                remote.cookies.clear()
                assert remote.post(route+"challenge").status_code == 401
                remote.cookies.set("owner","two")
                assert remote.post(route+"challenge").status_code == 409
                remote.cookies.set("owner","one")
                assert remote.post(route+"challenge",headers={"origin":"https://wrong.trycloudflare.com"}).status_code == 403
                reply = remote.post(route+"challenge")
                assert reply.headers["cache-control"] == "no-store"
                assert reply.json()["argv"] == argv
                def send(data, token):
                    return remote.post(route+"confirm", content=data, headers={
                        "content-type":"application/octet-stream", "x-swarm-ticket":token})
                assert send(b"invalid", item.token).status_code == 400
                assert send(bytes(384), "old").status_code == 400
                remote.cookies.set("owner","two")
                assert send(bytes(384), item.token).status_code == 409
                remote.cookies.set("owner","one")
                assert send(bytes(384), item.token).status_code == 202
                assert not mobile.pending("abc")
                assert send(bytes(384), item.token).status_code == 409
                # Invalid OAEP data must never launch sudo.
                assert await mobile.authorize(item, bytes(384)) == 1
            assert mobile.current(argv) is None
    asyncio.run(run())


def test_mobile_disabled_without_browser_and_expires(remote):
    async def run():
        args = ["/usr/bin/systemctl","stop","example-only.service"]
        async with mobile.offer("abc","T1",args) as ticket:
            assert ticket is None
        with mobile.browser("one"):
            async with mobile.offer("abc","T1",args) as ticket:
                ticket.deadline = time.monotonic()-1
                assert not mobile.pending("abc")
                assert not ticket.claim()
                remote.cookies.set("owner","one")
                assert remote.post("/api/chat/admin/challenge").status_code == 409
    asyncio.run(run())


def test_decline_and_wrong_action(remote, system_program_fixture):
    import admin_program
    base="/api/chat/admin/"
    async def run():
        argv=["/usr/bin/true"]
        program=admin_program.Program(tuple(argv),admin_program._identity(argv[0]),False,"plan",1,"unit","T1")
        remote.cookies.set("owner","one")
        with mobile.browser("one"):
            async with mobile.offer("abc","T1",argv,program=program) as ticket:
                data=remote.post(base+"challenge").json()
                assert data["program"]["digest"]==program.digest()
                headers={"x-swarm-ticket":data["token"],"content-type":"application/octet-stream"}
                assert remote.post(base+"confirm",headers=headers,content=bytes(384)).status_code==409
                assert not ticket.answer.done()
                assert remote.post(base+"decline",headers=headers).status_code==204
                assert ticket.answer.result() is None
                headers["x-swarm-program"]=program.digest()
                assert remote.post(base+"confirm",headers=headers,content=bytes(384)).status_code==409
    asyncio.run(run())
