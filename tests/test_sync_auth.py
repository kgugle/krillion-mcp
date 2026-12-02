import asyncio
import json
from contextlib import closing

import httpx
import pytest
from conftest import MemoryVault, daily, friends, history

from krillion_mcp.auth import Auth
from krillion_mcp.errors import KrillionError
from krillion_mcp.network import API
from krillion_mcp.sync import Sync


def handler(request):
    if request.url.host == "securetoken.googleapis.com":
        return httpx.Response(
            200,
            json={
                "user_id": "synthetic-user",
                "id_token": "ID_SECRET",
                "refresh_token": "ROTATED_SECRET",
                "expires_in": "3600",
            },
        )
    if request.url.path == "/api/account/progress":
        assert request.headers["Authorization"] == "Bearer ID_SECRET"
        return httpx.Response(200, content=history())
    if request.url.path == "/api/friends":
        return httpx.Response(200, json=friends())
    if request.url.path == "/api/today":
        return httpx.Response(200, json=daily())
    if request.url.path == "/api/answer-popularity":
        return httpx.Response(
            200,
            json={
                "date": daily()["date"],
                "asOf": "2026-07-16T21:00:00Z",
                "prompts": {"p1": {"Example": 10}},
            },
        )
    raise AssertionError(str(request.url))


async def test_full_sync_and_token_rotation(store):
    vault = MemoryVault(json.dumps({"refresh_token": "INITIAL_SECRET"}))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        auth = Auth(client, store, vault)
        result = await Sync(store, API(client), auth).run()
        assert result["status"] == "success"
        assert json.loads(vault.value)["refresh_token"] == "ROTATED_SECRET"
        assert await auth.token() == "ID_SECRET"
    with closing(store.connect()) as db:
        for row in db.execute("SELECT body FROM raw_payloads"):
            assert b"_SECRET" not in row[0]
        assert db.execute("SELECT count(*) FROM current_self_results").fetchone()[0] == 1


async def test_missing_auth_still_syncs_public_data(store):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await Sync(store, API(client), Auth(client, store, MemoryVault())).run()
    assert result["status"] == "partial"
    assert result["collections"]["friends"] == "needs_login"
    assert result["collections"]["popularity"] == "complete"


async def test_repeated_cursor_marks_history_partial(store):
    def bad(request):
        if request.url.path == "/api/account/progress":
            return httpx.Response(
                200,
                content=history(next_cursor="repeat")
                if request.url.params.get("after") == ""
                else json.dumps({"records": [], "next": "repeat"}).encode(),
            )
        return handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad)) as client:
        result = await Sync(
            store,
            API(client),
            Auth(client, store, MemoryVault(json.dumps({"refresh_token": "secret"}))),
        ).run(False)
    assert result["collections"]["history"] == "history_pagination_invalid"
    assert store.query("SELECT count(*) FROM current_self_results", [])["rows"] == [[0]]


async def test_auth_error_is_sanitized(store):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(400, text="SENSITIVE_UPSTREAM_BODY"))
    ) as client:
        with pytest.raises(KrillionError) as err:
            await Auth(client, store, MemoryVault()).login("secret")
    assert str(err.value) == "needs_login"


async def test_identity_change_does_not_replace_credential(store):
    store.bind("other-user")
    vault = MemoryVault("unchanged")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(KrillionError, match="account_mismatch"):
            await Auth(client, store, vault).login("secret")
    assert vault.value == "unchanged"


async def test_redirect_never_followed(store):
    calls = []

    def redirect(request):
        calls.append(request.url)
        return httpx.Response(302, headers={"Location": "https://untrusted.example/"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect)) as client:
        with pytest.raises(KrillionError):
            await API(client).get("/api/friends", bearer="secret")
    assert len(calls) == 1


async def test_concurrent_sync_rejected_and_cancel_releases_lock(store):
    started = asyncio.Event()

    async def slow(request):
        started.set()
        await asyncio.sleep(30)
        return handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as client:
        sync = Sync(store, API(client), Auth(client, store, MemoryVault()))
        task = asyncio.create_task(sync.run())
        await started.wait()
        with pytest.raises(KrillionError, match="sync_already_running"):
            await sync.run()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not sync.lock.is_locked
    assert store.status()["last_run"]["status"] == "error"


async def test_duplicate_history_record_not_promoted(store):
    def duplicate(request):
        if request.url.path == "/api/account/progress":
            return httpx.Response(
                200,
                content=history(next_cursor="page2" if request.url.params["after"] == "" else None),
            )
        return handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(duplicate)) as client:
        result = await Sync(
            store,
            API(client),
            Auth(client, store, MemoryVault(json.dumps({"refresh_token": "secret"}))),
        ).run(False)
    assert result["collections"]["history"] == "history_duplicate_record"
    assert store.query("SELECT count(*) FROM current_self_results", [])["rows"] == [[0]]


async def test_response_size_limit(monkeypatch):
    import krillion_mcp.network as network

    monkeypatch.setattr(network, "MAX_RESPONSE_BYTES", 8)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"0123456789"))
    ) as client:
        with pytest.raises(KrillionError, match="response_too_large"):
            await API(client).get("/api/today")


async def test_logout_in_another_process_invalidates_memory_token(store):
    vault = MemoryVault()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        auth = Auth(client, store, vault)
        await auth.login("secret")
        assert await auth.token() == "ID_SECRET"
        vault.delete()
        with pytest.raises(KrillionError, match="needs_login"):
            await auth.token()


async def test_failed_run_creation_releases_process_lock(store, monkeypatch):
    def fail():
        raise KrillionError("storage_unavailable")

    monkeypatch.setattr(store, "start_run", fail)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        sync = Sync(store, API(client), Auth(client, store, MemoryVault()))
        with pytest.raises(KrillionError, match="storage_unavailable"):
            await sync.run()
        assert not sync.lock.is_locked
