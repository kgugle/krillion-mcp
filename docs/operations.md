# Local operation

## Authentication

`krillion-mcp login` imports an existing Firebase refresh credential via a hidden interactive prompt. It must come from your own authorized Krillion session. The server does not discover/extract tokens from browsers. A standalone supported OAuth bootstrap is still an open integration item; the command is intentionally explicit about this limitation.

Credentials live in the OS keyring, namespaced by the resolved data directory. Moving a directory requires login again. The public Firebase project key is not a credential. The data directory becomes bound to the UID returned by Google's refresh endpoint. Another UID requires a different directory; logout does not reassign the data. Stored credentials may expire or be revoked: sync reports `needs_login` rather than repeatedly retrying. `credential_stored` means present, not a claim that it remains valid.

## Daily sync

The MCP server syncs at startup and hourly while running; `--no-auto-sync` disables background traffic. A separate `sync` CLI supports scheduling when the MCP host is closed. A machine that is off cannot collect the daily friends board. Own history can be reconciled later; historical friend boards may be permanently missed. A single daily sample may miss friends who play later; the timestamps make coverage explicit.

For macOS, `examples/launchd.plist.example` is a template. Replace every absolute path, then install it with your normal launchd workflow if desired. `RunAtLoad` supports catch-up after login; calendar triggers can catch up after sleep. Schedule based on your routine and Krillion's midnight America/New_York reset, not a fixed UTC offset. No credential appears in the job file. This repository does not install a scheduler for you.

The sync process lock prevents overlapping CLI and MCP syncs. Network waits are bounded; each run has a 90-second total asynchronous deadline, each request a 20-second timeout and a 16 MiB decoded-body limit. Transient GET failures retry at most twice. History stops at repeated cursors, duplicate record keys, or 200 pages. No partial history traversal is promoted to current data. Collection outcomes remain inspectable, even if another stream fails.

## Data and backups

The database uses WAL. Back up with SQLite's backup API (or the `sqlite3` `.backup` command); do not copy only the main file while a writer runs. Directory/file permissions restrict newly created local data. Raw responses remain private and should not be committed or attached to public bug reports. The repository `.gitignore` excludes database files and common secret files.

All observations are retained by default. Normalized popularity rows are currently materialized per observation, so frequent sampling increases storage even when a payload repeats. For low-volume collection use a daily CLI sync and offline MCP serving. Future compaction must preserve observation provenance and never silently delete history. Report/storage growth and migration tooling are intentionally future work, not claimed shipped features.

## Review and release

All implementation commits belong to one feature branch and PR; `main` holds only the initial project scaffold until review. The PyPI project and MCP registry entry are not published. The registry manifest is an example to validate before a future release, not an instruction to install an unrelated package. Use a local checkout and `uv sync --frozen` today.
