# Local schema and source alignment

This is a local observation model of Krillion's exposed entities, not a reconstruction of its private physical DDL. Krillion says account data is stored in Neon under the Firebase account ID. We have no database access. The contract evidence is in [upstream-contracts.md](upstream-contracts.md).

## Relationships

```mermaid
erDiagram
    accounts ||--o{ sync_runs : owns
    sync_runs ||--o{ sync_collections : tracks
    sync_runs ||--o{ observations : collects
    raw_payloads ||--o{ observations : supplies
    games ||--o{ game_rounds : contains
    game_rounds ||--o{ round_versions : observed_as
    observations ||--o{ result_snapshots : records
    games ||--o{ result_snapshots : played
    result_snapshots ||--o{ round_results : contains
    observations ||--o| friend_boards : captures
    friend_boards ||--o{ friend_entries : lists
    result_snapshots o|--o{ friend_entries : details
    game_rounds ||--o{ answer_sets : accepts
    answer_sets ||--o{ accepted_answers : contains
    accepted_answers ||--o{ answer_aliases : recognizes
    game_rounds ||--o{ answer_popularity : counted
```

## Tables

| Table | Key | Main facts |
|---|---|---|
| `accounts` | `account_id` | Local profile bound to one verified Firebase UID. No credential columns. |
| `sync_runs` | `run_id` | Start/end and overall success/partial/error. |
| `sync_collections` | `(run_id, collection)` | Independent status for history, friends, daily, popularity, reveal; error code and records seen. |
| `raw_payloads` | `payload_id`; unique `(account_id, sha256)` | Source entity bytes, MIME type, recorded redaction paths. Hash is over stored bytes. |
| `observations` | `observation_id`; unique `(run_id, collection, resource_key)` | Fetch time, source as-of time, raw pointer, parser version/status, pagination. |
| `games` | `game_id`; unique `(kind, scope, source_game_key)` | Upstream game identity and date where known. |
| `game_rounds` | `(game_id, round_number)` | Round position in that game; not a global prompt ID. |
| `round_versions` | `(observation_id, game_id, round_number)` | Observed prompt ID, exact text, optional version, source pointer. |
| `result_snapshots` | `result_id`; unique `(observation_id, source_record_key)` | Own/friend result, identity confidence, total, availability, source version. |
| `round_results` | `(result_id, round_number)` | Typed/canonical/display text, source tier and points. Composite FKs keep rounds in the right game. |
| `friend_boards` | `observation_id` | Date, unlocked state and roster completeness. |
| `friend_entries` | `(observation_id, entry_number)` | Username, optional stable ID, self flag, rank, nullable total, result link in the same observation. |
| `answer_sets` | `answer_set_id`; unique observation/game/round | An observed reference answer list, version and completeness. |
| `accepted_answers` | `(answer_set_id, answer_number)` | Canonical/display text, tier, points, Krillion designation and optional enrichment. |
| `answer_aliases` | `(answer_set_id, answer_number, alias_number)` | Exact alternate accepted names; source order retained. |
| `answer_popularity` | `(observation_id, game_id, round_number, answer_text)` | Exact answer key and observed player count. |

## Identity and revision semantics

- `kind/scope/game` follows the first-party completion key. Daily scope is an ET date, archive scope is `archive`, and pack scope is the pack slug. Do not collapse daily and archive completions: they are distinct source records. The epoch mapping is verified client logic, not a locale assumption.
- IDs such as `p1` repeat across games. An answer's validity and tier belong to its prompt occurrence and observed catalog, not a global answer string.
- The client uses usernames in friend records and permits renames. Until a stable ID is observed, store `handle_only`; never claim a username is a durable person identity. Friendship start/end is not inferred from an incomplete or locked response.
- A -> B -> A source changes produce three observations referencing two deduplicated payloads. Reimporting the same run/resource is rejected. Repeated fetches are not gameplay attempts.
- `current_self_results` uses only the latest **fully traversed** history run, so deletions/empty successful histories are represented. Earlier raw data stays available for historical analysis. `current_self_rounds` joins its rounds. `latest_friend_boards` selects the newest board per day, including a locked/empty board rather than silently presenting old information as current.
- Source `tiers` exist even when round text does not. Points can be derived from the verified client tier mapping; the JSON pointer identifies the tier input. We keep unknown answer text NULL.
- Friend answers populate `display_answer`, never fabricated typed/canonical text. Unknown/unavailable is not an explicit blank or rejected answer; raw JSON preserves that distinction.
- Krillion designation comes from the source `krillion` tier, not the smallest popularity count. Popularity is mutable and potentially partial; missing answer keys do not mean zero.
- Catalog metadata stays in raw JSON plus optional `metadata_json` until a stable field deserves its own column. No speculative taxonomy, inferred skill scores, or persisted model analysis.

## Storage lifecycle

Enable foreign keys on every connection, WAL, a busy timeout and short transactions. A cross-process lock serializes sync/login. Raw bytes and parse status are committed even on contract validation failure; normalized writes use a savepoint and roll back together. Startup rejects a newer schema version. The released schema starts at version 1; the earlier chat prototype is a separate artifact and is not implicitly migrated.

The raw layer supports future re-parsing. An automatic parser-rebuild/migration command is not implemented in v0.1.0; future migrations must explicitly preserve observations and test against prior schema versions. Preserve UTC fetch timestamps separately from the source ET game date. Neither `asOf` nor a page cursor is assumed to be a complete-history watermark.
