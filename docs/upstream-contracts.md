# Observed Krillion contracts

Reviewed 2026-12-02. Sources are public first-party pages and JavaScript referenced by those pages. This is an unofficial integration; endpoints can change. No browser automation or authenticated session extraction was used for this implementation. No real account payloads are committed.

| Surface | Evidence | Implementation status |
|---|---|---|
| `GET /api/today` | Live 200: date, dayNumber, resetsAt, prompts(id,text). | Live public ingestion verified. |
| `GET /api/answer-popularity?date=...` | Live 200: date, asOf, prompts mapping prompt ID to answer/count map. | Live public ingestion verified; counts do not establish accepted-answer completeness. |
| `GET /api/account/progress?after=...` | Client paginates records/next with Firebase bearer; unauthenticated 401. | Contract adapter tested synthetically; authenticated E2E pending. |
| `GET /api/friends` | Client renders date/unlocked/leaderboard, username/self/rank/score/answers(prompt,answer,tier,score); unauthenticated 401. | Contract adapter tested synthetically; authenticated E2E pending. |
| `GET /api/account/purchases` | Client reads packs mapping pack ID to unlock credential. | Memory-only handling; no raw persistence. Authenticated E2E pending. |
| `GET /api/archive/{day}/reveal` | Client expects rounds with round/text/answers; archive day 139 returned 402 without entitlement. | Conservative parser and gated adapter; successful payload not yet verified. |
| Pack/unlimited reveal | Client constructs `${pack.apiBase}/${game}/reveal`, header `x-krillion-unlock`. | Only completed pack games and existing entitlements; authenticated E2E pending. |
| Daily answer reveal | Client calls a Next.js server action `renderDailyAnswerRound`. | Not implemented: do not pin an opaque deployment-specific action ID as a stable API. |

The client checks seven tiers and a matching total, and optionally seven prompts or seven rich result objects (`promptId`, `promptText`, `rawAnswer`, `answer`, `tier`, `score`, optional `displayAnswer`, `quip`). Its merge chooses highest score, then a deterministic richer-record tie break. We mirror record identity and preserve what the server actually returns; we do not re-run its merge or manufacture attempt history. Client tier points: miss 0, plankton 10, tooclever 15, schooler 30, rare 60, deepcut 85, krillion 100.

Reveal rounds are joined to completed prompts using trimmed/lowercased text, matching the first-party client; array order is not a round identity. Ambiguous or mismatched sheets are retained raw without creating catalog rows.

The client source establishes ET dates with epoch 2026-07-16. Archive entries precede today. Friends usernames may change every 30 days. Their full histories and email addresses are private, but displayed daily answers and round scores suffice for local comparisons. We only retain data the authenticated GET returns.

## Authentication

Firebase's public web project configuration identifies `krillion-io`. Its API key in `auth.py` is the published web application identifier, not a secret or a credential. ID tokens last approximately one hour; refresh credentials can renew them until invalidation/revocation. The refresh response's verified HTTPS `user_id` binds the local DB. Rotated refresh credentials replace the keyring value; ID tokens stay in memory. Account mismatch fails before replacing the stored credential. Login and sync share a process lock.

This does **not** solve independent Google sign-in. Krillion controls allowed clients/domains. A separately registered Google OAuth app is not assumed to work. The v0.1 CLI supports explicit terminal import of an already legitimately obtained refresh credential, with no command-line secret argument, no browser scraping and no chat-based credential elicitation. Maintainer-supported bootstrap is the preferred next integration step. Refresh behavior is mocked in tests until an actual account is connected.

## Sources

- [Privacy: storage, friends, account merge and Neon](https://krillion.io/privacy)
- [FAQ: curation, aliases and designated Krillion answer](https://krillion.io/faq)
- [Account/history client](https://krillion.io/_next/static/chunks/44csyey90qfcx.js)
- [Friends client](https://krillion.io/_next/static/chunks/10-bgg_lga954.js)
- [Archive/reveal client](https://krillion.io/_next/static/chunks/3njf_sv5d4piq.js)
- [Daily answer and popularity client](https://krillion.io/_next/static/chunks/430g5taaf5352.js)
- [Firebase sessions](https://firebase.google.com/docs/auth/admin/manage-sessions)
- [Firebase REST refresh](https://firebase.google.com/docs/reference/rest/auth#section-refresh-token)
- [MCP Python SDK v2.3.0 reference](https://github.com/modelcontextprotocol/python-sdk/tree/v2.3.0)
- [MCP tool protocol](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)

We can infer logical entities (users, saved completions, friend relationships, prompts, answer sets, popularity counts), but cannot establish upstream SQL table names, indexes, retention rules, or primary keys from these contracts. Our fetch/provenance tables are integration infrastructure, not claimed upstream tables.
