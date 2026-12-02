# Security boundaries

This is a local stdio server running with the desktop user's privileges. It has no remote HTTP listener. Keep its private data directory and OS keyring private; other code running as your OS user is outside this boundary.

Do not submit live payloads, refresh/ID/unlock tokens, or friend invite links in GitHub issues. Synthetic fixtures and stable error codes suffice. Known credential fields are redacted before source responses are persisted. Purchases and token endpoint responses are never persisted as raw data.

SQL protections are enforced by SQLite, not by a model instruction or SQL-prefix check. New functions/tables must be reviewed before entering the authorizer allowlists. Network adapters must use fixed service origins, no redirects, bounded reads and read-only upstream requests. New authentication methods must not assume that an unrelated OAuth client can access Krillion accounts.

CI tests credential rotation, account binding, secret redaction, partial sync recovery, pagination bounds, query write/file/extension denial, resource limits and MCP transport behavior. These tests do not constitute an external security audit. Authenticated live verification and a maintainer-supported login bootstrap remain release-readiness work.
