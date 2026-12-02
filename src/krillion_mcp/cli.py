from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import sys
from pathlib import Path

import httpx
from filelock import FileLock, Timeout

from .auth import Auth, KeychainVault
from .config import Config
from .errors import KrillionError
from .network import API
from .server import create_server
from .storage import Store
from .sync import Sync


async def command(args: argparse.Namespace, config: Config) -> None:
    store = Store(config.db_path)
    vault = KeychainVault(str(config.data_dir.resolve()))
    async with httpx.AsyncClient(trust_env=False) as client:
        auth = Auth(client, store, vault)
        if args.command == "sync":
            async with asyncio.timeout(90):
                result = await Sync(store, API(client), auth).run(not args.no_answers)
            print(json.dumps(result))
        elif args.command == "status":
            print(json.dumps(store.status(), indent=2))
        else:
            with FileLock(str(store.path) + ".sync.lock", timeout=0, mode=0o600):
                if args.command == "login":
                    if not sys.stdin.isatty():
                        raise KrillionError("login_requires_interactive_terminal")
                    print(
                        "Import your own existing Krillion Firebase refresh credential. This does not initiate Google OAuth.",
                        file=sys.stderr,
                    )
                    secret = getpass.getpass("Refresh token (hidden): ")
                    if not secret or len(secret) > 16384:
                        raise KrillionError("invalid_refresh_credential")
                    await auth.login(secret)
                    print("Credential verified and stored in the OS keyring.")
                elif args.command == "logout":
                    auth.logout()
                    print("Local credential removed. Saved game data retained.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Krillion MCP: local game data and analytics")
    parser.add_argument("--data-dir", type=Path, default=Config.default().data_dir)
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Run the MCP stdio server")
    serve.add_argument(
        "--no-auto-sync", action="store_true", help="Offline mode: no startup/background sync"
    )
    sync = sub.add_parser("sync", help="Run one bounded sync (suitable for an OS scheduler)")
    sync.add_argument("--no-answers", action="store_true")
    sub.add_parser("status")
    sub.add_parser("login", help="Import an existing refresh credential into the secure OS keyring")
    sub.add_parser("logout", help="Remove the local credential")
    args = parser.parse_args()
    config = Config(args.data_dir.expanduser().absolute(), not getattr(args, "no_auto_sync", False))
    try:
        if args.command == "serve":
            create_server(config).run(transport="stdio")
        else:
            asyncio.run(command(args, config))
    except (KrillionError, Timeout, TimeoutError) as e:
        print(
            e.code if isinstance(e, KrillionError) else "operation_busy_or_timed_out",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
