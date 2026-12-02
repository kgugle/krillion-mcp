from __future__ import annotations

import asyncio
from contextlib import closing
from typing import Any

from filelock import FileLock, Timeout

from .auth import Auth
from .contracts import Daily, History
from .errors import KrillionError
from .network import API, json_object
from .storage import Store


class Sync:
    def __init__(self, store: Store, api: API, auth: Auth) -> None:
        self.store, self.api, self.auth = store, api, auth
        self.lock = FileLock(str(store.path) + ".sync.lock", timeout=0, mode=0o600)

    async def run(self, include_answers: bool = True) -> dict[str, Any]:
        if self.lock.is_locked:
            raise KrillionError("sync_already_running")
        try:
            self.lock.acquire()
        except Timeout:
            raise KrillionError("sync_already_running") from None
        run: int | None = None
        reports: dict[str, str] = {}
        try:
            run = self.store.start_run()
            # Refresh failure must not prevent offline queries or public daily sync.
            token: str | None = None
            try:
                token = await self.auth.token()
            except KrillionError as e:
                for collection in ("history", "friends"):
                    self.store.collection(run, collection, "blocked", error=e.code)
                    reports[collection] = e.code
            if token:
                for name, task in (("history", self.history), ("friends", self.friends)):
                    self.store.collection(run, name, "running")
                    try:
                        count = await task(run, token)
                    except KrillionError as e:
                        self.store.collection(run, name, "partial", error=e.code)
                        reports[name] = e.code
                    else:
                        self.store.collection(run, name, "complete", count)
                        reports[name] = "complete"
            daily: Daily | None = None
            self.store.collection(run, "daily", "running")
            try:
                body = await self.api.get("/api/today")
                _, model = self.store.ingest(run, "daily", "/api/today", body)
                if not isinstance(model, Daily):
                    raise KrillionError("internal_contract_error")
                daily = model
                self.store.collection(run, "daily", "complete", 7)
                reports["daily"] = "complete"
            except KrillionError as e:
                self.store.collection(run, "daily", "error", error=e.code)
                reports["daily"] = e.code
            if daily:
                self.store.collection(run, "popularity", "running")
                try:
                    body = await self.api.get("/api/answer-popularity", params={"date": daily.date})
                    self.store.ingest(
                        run,
                        "popularity",
                        "/api/answer-popularity?date=" + daily.date,
                        body,
                        daily=daily,
                    )
                    self.store.collection(run, "popularity", "complete")
                    reports["popularity"] = "complete"
                except KrillionError as e:
                    self.store.collection(run, "popularity", "partial", error=e.code)
                    reports["popularity"] = e.code
            if include_answers and token and reports.get("history") == "complete":
                self.store.collection(run, "reveal", "running")
                try:
                    count = await self.reveals(run, token)
                    self.store.collection(run, "reveal", "complete", count)
                    reports["reveal"] = "complete"
                except KrillionError as e:
                    self.store.collection(run, "reveal", "partial", error=e.code)
                    reports["reveal"] = e.code
            status = "success" if all(s == "complete" for s in reports.values()) else "partial"
            self.store.finish_run(run, status)
            return {"run_id": run, "status": status, "collections": reports}
        except BaseException:
            if run is not None:
                self.store.finish_run(run, "error")
            raise
        finally:
            self.lock.release()

    async def authed(self, path: str, token: str, params: dict[str, str] | None = None) -> bytes:
        try:
            return await self.api.get(path, bearer=token, params=params)
        except KrillionError as e:
            if e.code != "needs_login":
                raise
            return await self.api.get(path, bearer=await self.auth.token(force=True), params=params)

    async def history(self, run: int, token: str) -> int:
        cursor: str | None = ""
        seen: set[str] = set()
        count = 0
        records_seen: set[tuple[str, str, int]] = set()
        # Bounded traversal. Only a complete traversal promotes current history.
        while cursor is not None:
            if cursor in seen or len(seen) >= 200:
                raise KrillionError("history_pagination_invalid")
            seen.add(cursor)
            body = await self.authed("/api/account/progress", token, {"after": cursor})
            from urllib.parse import urlencode

            resource = "/api/account/progress?" + urlencode({"after": cursor})
            _, model = self.store.ingest(run, "history", resource, body)
            if not isinstance(model, History):
                raise KrillionError("internal_contract_error")
            for record in model.records:
                key = (record.kind, record.scope, record.game)
                if key in records_seen:
                    raise KrillionError("history_duplicate_record")
                records_seen.add(key)
            count += len(model.records)
            cursor = model.next
            if cursor is not None:
                await asyncio.sleep(0.1)
        return count

    async def friends(self, run: int, token: str) -> int:
        body = await self.authed("/api/friends", token)
        self.store.ingest(run, "friends", "/api/friends", body)
        return len(json_object(body)["leaderboard"])

    async def reveals(self, run: int, token: str) -> int:
        # Only explicitly recorded archive/pack completions. No speculative mapping
        # of daily completions to archive unlocks; no server-action ID replay.
        with closing(self.store.connect()) as db:
            games = db.execute(
                "SELECT DISTINCT g.game_id,g.kind,g.scope,g.source_game_key FROM games g JOIN current_self_results c USING(game_id) WHERE g.kind IN ('archive','pack') AND NOT EXISTS (SELECT 1 FROM answer_sets a WHERE a.game_id=g.game_id) ORDER BY g.game_id DESC LIMIT 5"
            ).fetchall()
        if not games:
            return 0
        purchases = json_object(await self.authed("/api/account/purchases", token))
        packs = purchases.get("packs")
        if not isinstance(packs, dict):
            raise KrillionError("purchase_contract_changed")
        count = 0
        for game in games:
            pack = "classic" if game["kind"] == "archive" else game["scope"]
            unlock = packs.get(pack)
            if not isinstance(unlock, str) or not unlock:
                raise KrillionError("answer_set_requires_existing_unlock")
            base = (
                "/api/archive"
                if game["kind"] == "archive"
                else "/api/unlimited"
                if pack == "classic"
                else "/api/packs/" + pack
            )
            path = f"{base}/{game['source_game_key']}/reveal"
            body = await self.api.get(path, unlock=unlock)
            self.store.ingest(run, "reveal", path, body, game_id=game["game_id"])
            count += 1
            await asyncio.sleep(0.2)
        return count
