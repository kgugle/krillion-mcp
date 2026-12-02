"""Explicit opt-in smoke: public GETs only; temporary DB, no credentials, no purchases."""

import asyncio
import json
import tempfile
from pathlib import Path

import httpx

from krillion_mcp.contracts import Daily
from krillion_mcp.network import API
from krillion_mcp.storage import Store


async def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory) / "smoke.sqlite")
        run = store.start_run()
        async with httpx.AsyncClient(trust_env=False) as client:
            api = API(client)
            _, daily = store.ingest(run, "daily", "/api/today", await api.get("/api/today"))
            assert isinstance(daily, Daily)
            body = await api.get("/api/answer-popularity", params={"date": daily.date})
            store.ingest(
                run, "popularity", "/api/answer-popularity?date=" + daily.date, body, daily=daily
            )
        rows = store.query("SELECT count(*) FROM answer_popularity", [])["rows"][0][0]
        print(
            json.dumps(
                {
                    "public_daily": "passed",
                    "popularity_rows": rows,
                    "account_access": "not_attempted",
                }
            )
        )


if __name__ == "__main__":
    asyncio.run(main())
