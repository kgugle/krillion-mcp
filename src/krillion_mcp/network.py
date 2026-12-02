from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from .errors import KrillionError

MAX_RESPONSE_BYTES = 16 * 1024 * 1024


async def bounded_request(
    client: httpx.AsyncClient, method: str, url: str, **kwargs: Any
) -> tuple[int, bytes]:
    """No redirects, fixed service URLs at callers, bounded decompressed bytes."""
    try:
        async with client.stream(method, url, follow_redirects=False, timeout=20, **kwargs) as res:
            body = bytearray()
            async for chunk in res.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise KrillionError("response_too_large")
            return res.status_code, bytes(body)
    except httpx.HTTPError:
        raise KrillionError("network_unavailable") from None


class API:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def get(
        self,
        path: str,
        *,
        bearer: str | None = None,
        unlock: str | None = None,
        params: dict[str, str] | None = None,
    ) -> bytes:
        if not path.startswith("/api/") or ".." in path or "?" in path or "#" in path:
            raise KrillionError("invalid_api_path")
        headers = {"Accept": "application/json", "User-Agent": "krillion-mcp/0.1.0"}
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        if unlock:
            headers["x-krillion-unlock"] = unlock
        for attempt in range(3):
            status, body = await bounded_request(
                self.client, "GET", "https://krillion.io" + path, headers=headers, params=params
            )
            if status in (429, 502, 503, 504) and attempt < 2:
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            if status == 401:
                raise KrillionError("needs_login")
            if status in (402, 403):
                raise KrillionError("access_not_available")
            if status != 200:
                raise KrillionError("upstream_request_failed")
            return body
        raise KrillionError("upstream_request_failed")


def json_object(body: bytes) -> dict[str, Any]:
    try:
        value = json.loads(body)
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (ValueError, UnicodeError):
        raise KrillionError("invalid_json_response") from None
