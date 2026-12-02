from __future__ import annotations

import hashlib
import json
import time
from typing import Protocol

import httpx
import keyring
from keyring.errors import KeyringError

from .errors import KrillionError
from .network import bounded_request, json_object
from .storage import Store

# Public Firebase web application configuration, observed in Krillion's web client.
# This identifies the project; it is NOT a credential or an OAuth client secret.
FIREBASE_API_KEY = "AIzaSyBaZVDjFZV4zv5OaOApvy-nVQSOl0bf_ok"


class Vault(Protocol):
    def get(self) -> str | None: ...
    def set(self, value: str) -> None: ...
    def delete(self) -> None: ...


class KeychainVault:
    def __init__(self, namespace: str) -> None:
        self.service = "krillion-mcp"
        self.username = hashlib.sha256(namespace.encode()).hexdigest()

    @staticmethod
    def _check_backend() -> None:
        module = type(keyring.get_keyring()).__module__
        if module not in {
            "keyring.backends.macOS",
            "keyring.backends.SecretService",
            "keyring.backends.Windows",
        }:
            raise KrillionError("secure_keyring_unavailable")

    def get(self) -> str | None:
        try:
            self._check_backend()
            return keyring.get_password(self.service, self.username)
        except KeyringError:
            raise KrillionError("secure_keyring_unavailable") from None

    def set(self, value: str) -> None:
        try:
            self._check_backend()
            keyring.set_password(self.service, self.username, value)
        except KeyringError:
            raise KrillionError("secure_keyring_unavailable") from None

    def delete(self) -> None:
        try:
            self._check_backend()
            if self.get() is not None:
                keyring.delete_password(self.service, self.username)
        except KeyringError:
            raise KrillionError("secure_keyring_unavailable") from None


class Auth:
    """Call under the shared process lock; secrets never enter tool schemas/storage."""

    def __init__(self, client: httpx.AsyncClient, store: Store, vault: Vault) -> None:
        self.client, self.store, self.vault = client, store, vault
        self._id_token: str | None = None
        self._expires = 0.0

    async def login(self, refresh_token: str) -> None:
        await self._refresh(refresh_token)

    async def token(self, force: bool = False) -> str:
        saved = self.vault.get()
        if not saved:
            self._id_token = None
            raise KrillionError("needs_login")
        if not force and self._id_token and self._expires > time.monotonic() + 60:
            return self._id_token
        try:
            refresh = json.loads(saved)["refresh_token"]
            if not isinstance(refresh, str) or not refresh:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise KrillionError("needs_login") from None
        return await self._refresh(refresh)

    async def _refresh(self, refresh: str) -> str:
        status, body = await bounded_request(
            self.client,
            "POST",
            "https://securetoken.googleapis.com/v1/token",
            params={"key": FIREBASE_API_KEY},
            data={"grant_type": "refresh_token", "refresh_token": refresh},
        )
        if status != 200:
            self._id_token = None
            raise KrillionError("needs_login" if status in (400, 401, 403) else "auth_unavailable")
        data = json_object(body)
        try:
            uid, token, rotated = data["user_id"], data["id_token"], data["refresh_token"]
            expires = int(data["expires_in"])
            if (
                not isinstance(uid, str)
                or not uid
                or not isinstance(token, str)
                or not token
                or not isinstance(rotated, str)
                or not rotated
                or expires <= 0
            ):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise KrillionError("invalid_auth_response") from None
        # Identity comes from Google's HTTPS response, never an unverified decoded JWT.
        self.store.bind(uid)
        self.vault.set(json.dumps({"refresh_token": rotated}))
        self._id_token, self._expires = token, time.monotonic() + min(expires, 3600)
        return token

    def logout(self) -> None:
        self.vault.delete()
        self._id_token = None
        self._expires = 0
