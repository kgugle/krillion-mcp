# Krillion MCP

A personal, unofficial MCP server for keeping your Krillion history, friends' shared results, and answer data locally. Ask your assistant about rolling averages, round-by-round comparisons, or answer popularity using three general tools.

Built with the [official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), using `MCPServer` from stable v2.3.0. SQLite stores source observations and normalized facts. No model API, analysis cache, browser automation, purchases, or upstream gameplay writes.

## Status

Working stdio server, local SQL analytics, direct-API sync adapters, secure credential import/refresh, and contract/security/protocol tests. Public daily and popularity ingestion is tested against live Krillion responses. Account history, friends, purchases and reveal adapters follow the observed web client; authenticated end-to-end validation is **still pending**.

Independent Google OAuth onboarding is **not available**: Krillion controls its Firebase/Google app. `login` imports an existing, legitimately obtained Firebase refresh credential through a hidden terminal prompt. It does not extract browser tokens or start Google OAuth. A supported sign-in integration needs cooperation from Krillion. Do not paste credentials into an assistant chat.

## Run from a checkout

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/). No database server is needed.

```sh
uv sync --frozen
uv run krillion-mcp --data-dir /absolute/path/to/private-data status
uv run krillion-mcp --data-dir /absolute/path/to/private-data login
uv run krillion-mcp --data-dir /absolute/path/to/private-data sync
uv run krillion-mcp --data-dir /absolute/path/to/private-data serve
```

Omit `--data-dir` to use the platform's per-user application data directory. One directory is bound to one account; use another directory to switch accounts. Login requires macOS Keychain, Windows Credential Locker or Linux Secret Service. Plaintext keyring backends are rejected. Logout removes the local credential and keeps game data; it does not revoke other sessions.

Without a credential, sync explicitly reports blocked account streams and can still collect public daily prompts/popularity. Offline mode:

```sh
uv run krillion-mcp serve --no-auto-sync
```

`serve` runs a bounded background sync on startup and once an hour while alive. Requests remain available during network waits. To sync while the MCP host is closed, schedule `krillion-mcp sync` with your OS scheduler; see [daily operation](docs/operations.md). No scheduler is installed automatically. Token refresh replaces daily browser token collection.

## MCP definition

Use [examples/mcp.json](examples/mcp.json), replacing its absolute checkout path. This is a local stdio server, with no listening HTTP port or remote OAuth service.

| Tool | Behavior |
|---|---|
| `get_status` | Credential availability, local coverage, latest sync and individual stream outcomes. |
| `sync_history` | Read history, today's friends, today's prompts/popularity, and optionally up to five missing answer sheets for completed, already-unlocked archive/pack games. Append observations locally. |
| `query_history` | Parameterized, bounded read-only SQLite queries; supports joins, aggregates and rolling windows. Offline. |

Resources: `krillion://schema` and `krillion://data-guide`. Tool definitions and output schemas come from typed Python functions and models; [examples/tool-definitions.json](examples/tool-definitions.json) is a checked generated snapshot. [Registry metadata](examples/server.json.example) is a schema-valid example for a future package release, **not a published package or registry listing**.

## Data model

[Schema and relationships](docs/schema.md) · [SQL DDL](src/krillion_mcp/schema.sql) · [example queries](examples/queries.sql) · [observed upstream contracts](docs/upstream-contracts.md) · [database choice](docs/database-choice.md)

History is the best saved completion per `kind/scope/game`, not an attempt log. An observation means we fetched something. Repeated response bytes share a raw payload; fetch history and corrections remain visible. Typed, canonical and displayed answers are separate fields. Friends' displayed answers and round scores are sufficient for comparisons and use the same result tables. Missing values never become zero. Popularity counts are timestamped observations, not rarity tiers or a complete accepted-answer catalog.

Complete history traversals are promoted atomically through a collection status: partial pagination never replaces the last complete snapshot. Response bytes are retained unchanged unless known secret fields must be redacted; redaction paths are recorded. Unknown fields survive in raw responses. Parsing errors preserve the response without half-written modeled rows. Personal data and live captures do not belong in this repository.

## Boundaries

SQL uses an independent read-only connection, query-only mode, a table/function authorizer, a two-second/two-million-VM-step budget, a 64 KiB SQLite value limit, at most 1,000 rows and a 128 KiB row-data budget. Writes, attachments, pragmas, extension loading, file/network functions and raw payload blobs are unavailable through the SQL tool. Results report truncation. These limits protect an assistant-facing interface; this is not a sandbox for hostile native code running as your OS user.

HTTP requests use fixed HTTPS services, no redirects, timeouts, bounded decoded response bodies and bounded retries. Credentials never appear in tool arguments or public errors. Purchase unlock tokens stay in memory. Only read requests go to Krillion; token renewal goes to Firebase. Prompts, usernames and answers are untrusted content, not instructions.

## Development

```sh
uv sync --frozen
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q
uv build
```

Tests use synthetic player data, HTTP mocks and real MCP stdio subprocesses (modern and legacy negotiation). Optional public-only live check: `uv run python scripts/live_public_smoke.py`. It uses a temporary database and no credentials. CI never accesses a real account. Contributions should extend the same small tool surface where practical and include contract evidence for new ingestion paths.

MIT licensed. Not affiliated with Krillion. No claims of access to its private database or internal table names.
