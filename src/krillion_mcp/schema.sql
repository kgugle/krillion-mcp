-- Krillion local store v1. Raw observations are the source of truth.
-- Enable foreign_keys on EVERY connection. UTC timestamps; game dates use upstream ET.
-- No credentials, invite secrets, generated reports, or inferred attempts.
PRAGMA foreign_keys=ON;
PRAGMA user_version=1;
CREATE TABLE accounts (
 account_id TEXT PRIMARY KEY, source_user_id TEXT UNIQUE, label TEXT
);
CREATE TABLE sync_runs (
 run_id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts,
 started_at TEXT NOT NULL, finished_at TEXT,
 status TEXT NOT NULL CHECK(status IN ('running','success','partial','error')), note TEXT,
 UNIQUE(run_id,account_id)
);
CREATE TABLE sync_collections (
 run_id INTEGER NOT NULL REFERENCES sync_runs, collection TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('running','complete','partial','blocked','error','skipped')),
 error_code TEXT, records_seen INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(run_id,collection)
);
CREATE TABLE raw_payloads (
 payload_id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts,
 sha256 TEXT NOT NULL CHECK(length(sha256)=64), media_type TEXT NOT NULL,
 body BLOB NOT NULL, -- HTTP entity bytes, not reserialized JSON
 redacted_paths_json TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(redacted_paths_json)),
 UNIQUE(account_id,sha256), UNIQUE(payload_id,account_id)
);
CREATE TABLE observations (
 observation_id INTEGER PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts,
 run_id INTEGER NOT NULL, payload_id INTEGER,
 collection TEXT NOT NULL, -- history/friends/daily/reveal/popularity/legacy_seed
 resource_key TEXT NOT NULL, -- sanitized URL/logical request key, no credentials
 fetched_at TEXT NOT NULL, source_as_of TEXT, http_status INTEGER,
 outcome TEXT NOT NULL CHECK(outcome IN ('ok','locked','unauthorized','error','seed')),
 completeness TEXT NOT NULL DEFAULT 'unknown' CHECK(completeness IN ('complete','partial','unknown')),
 parser_version TEXT NOT NULL, parse_status TEXT NOT NULL DEFAULT 'pending'
 CHECK(parse_status IN ('pending','parsed','failed')), parse_error TEXT,
 page_cursor TEXT, next_cursor TEXT,
 UNIQUE(run_id,collection,resource_key),
 FOREIGN KEY(run_id,account_id) REFERENCES sync_runs(run_id,account_id),
 FOREIGN KEY(payload_id,account_id) REFERENCES raw_payloads(payload_id,account_id)
);
CREATE INDEX observations_lookup ON observations(account_id,collection,resource_key,observation_id);
CREATE TABLE games (
 game_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, scope TEXT NOT NULL,
 source_game_key TEXT NOT NULL, game_date TEXT,
 first_observation_id INTEGER NOT NULL REFERENCES observations,
 UNIQUE(kind,scope,source_game_key)
);
-- Prompt IDs such as p1 are scoped to a game. Do not equate archive and daily
-- games solely because their numbers/text match: preserve the upstream identities.
CREATE TABLE game_rounds (
 game_id INTEGER NOT NULL REFERENCES games, round_number INTEGER NOT NULL CHECK(round_number>0),
 PRIMARY KEY(game_id,round_number)
);
CREATE TABLE round_versions (
 observation_id INTEGER NOT NULL REFERENCES observations, game_id INTEGER NOT NULL,
 round_number INTEGER NOT NULL, source_prompt_id TEXT, prompt_text TEXT,
 source_version TEXT, source_pointer TEXT NOT NULL,
 PRIMARY KEY(observation_id,game_id,round_number),
 FOREIGN KEY(game_id,round_number) REFERENCES game_rounds
);
CREATE TABLE result_snapshots (
 result_id INTEGER PRIMARY KEY, observation_id INTEGER NOT NULL REFERENCES observations,
 game_id INTEGER NOT NULL REFERENCES games, source_record_key TEXT NOT NULL,
 subject_kind TEXT NOT NULL CHECK(subject_kind IN ('self','friend')),
 subject_key TEXT NOT NULL, -- source UID if known; otherwise provisional handle
 identity_quality TEXT NOT NULL CHECK(identity_quality IN ('account','source_id','handle_only')),
 username TEXT, score INTEGER CHECK(score>=0), source_version TEXT,
 answers_state TEXT NOT NULL CHECK(answers_state IN ('available','partial','private_or_unavailable','unknown')),
 source_pointer TEXT NOT NULL, UNIQUE(observation_id,source_record_key), UNIQUE(result_id,game_id)
);
CREATE INDEX results_lookup ON result_snapshots(game_id,subject_kind,subject_key,observation_id);
CREATE TABLE round_results (
 result_id INTEGER NOT NULL, game_id INTEGER NOT NULL, round_number INTEGER NOT NULL,
 raw_answer TEXT, canonical_answer TEXT, display_answer TEXT, tier TEXT,
 score INTEGER CHECK(score>=0), source_pointer TEXT NOT NULL,
 PRIMARY KEY(result_id,round_number),
 FOREIGN KEY(result_id,game_id) REFERENCES result_snapshots(result_id,game_id),
 FOREIGN KEY(game_id,round_number) REFERENCES game_rounds
);
-- Typed/canonical/display answers are distinct. Populate only source-known fields.
CREATE TABLE friend_boards (
 observation_id INTEGER PRIMARY KEY REFERENCES observations, game_date TEXT NOT NULL,
 unlocked INTEGER CHECK(unlocked IN (0,1)),
 roster_completeness TEXT NOT NULL CHECK(roster_completeness IN ('complete','partial','unknown'))
);
CREATE TABLE friend_entries (
 observation_id INTEGER NOT NULL REFERENCES friend_boards, entry_number INTEGER NOT NULL CHECK(entry_number>=0),
 source_user_id TEXT, username TEXT NOT NULL, is_self INTEGER NOT NULL CHECK(is_self IN (0,1)),
 rank INTEGER CHECK(rank>0), score INTEGER CHECK(score>=0),
 answers_state TEXT NOT NULL CHECK(answers_state IN ('available','partial','private_or_unavailable','unknown')),
 result_id INTEGER, source_pointer TEXT NOT NULL, PRIMARY KEY(observation_id,entry_number),
 FOREIGN KEY(result_id,observation_id) REFERENCES result_snapshots(result_id,observation_id)
);
CREATE UNIQUE INDEX result_observation_key ON result_snapshots(result_id,observation_id);
-- Friend shared answers use result_snapshots + round_results under the same observation.
-- Do not merge handle-only identities across renamed/reused usernames.
-- NULL scores are unavailable/unplayed, not zero. Missing answers aren't proof of a miss.
CREATE TABLE answer_sets (
 answer_set_id INTEGER PRIMARY KEY, observation_id INTEGER NOT NULL REFERENCES observations,
 game_id INTEGER NOT NULL, round_number INTEGER NOT NULL, source_version TEXT,
 completeness TEXT NOT NULL CHECK(completeness IN ('complete','partial','unknown')),
 source_pointer TEXT NOT NULL, UNIQUE(observation_id,game_id,round_number),
 FOREIGN KEY(game_id,round_number) REFERENCES game_rounds
);
CREATE TABLE accepted_answers (
 answer_set_id INTEGER NOT NULL REFERENCES answer_sets, answer_number INTEGER NOT NULL CHECK(answer_number>=0),
 source_answer_id TEXT, canonical_answer TEXT NOT NULL, display_answer TEXT,
 tier TEXT, score INTEGER CHECK(score>=0), is_krillion INTEGER CHECK(is_krillion IN (0,1)),
 metadata_json TEXT CHECK(metadata_json IS NULL OR json_valid(metadata_json)), source_pointer TEXT NOT NULL,
 PRIMARY KEY(answer_set_id,answer_number)
);
CREATE INDEX accepted_answer_text ON accepted_answers(canonical_answer);
CREATE TABLE answer_aliases (
 answer_set_id INTEGER NOT NULL, answer_number INTEGER NOT NULL,
 alias_number INTEGER NOT NULL CHECK(alias_number>=0), alias TEXT NOT NULL,
 PRIMARY KEY(answer_set_id,answer_number,alias_number),
 FOREIGN KEY(answer_set_id,answer_number) REFERENCES accepted_answers
);
CREATE TABLE answer_popularity (
 observation_id INTEGER NOT NULL REFERENCES observations, game_id INTEGER NOT NULL,
 round_number INTEGER NOT NULL, answer_text TEXT NOT NULL,
 player_count INTEGER NOT NULL CHECK(player_count>=0), source_pointer TEXT NOT NULL,
 PRIMARY KEY(observation_id,game_id,round_number,answer_text),
 FOREIGN KEY(game_id,round_number) REFERENCES game_rounds
);
-- Popularity belongs to observations.source_as_of. Missing entries do NOT mean 0.
-- Counts do not establish full accepted answer sets, tiers, or the Krillion designation.
-- Keep unfamiliar enrichment (IMDb/Goodreads/familiarity) in raw + metadata JSON.
CREATE VIEW current_self_results AS
SELECT r.*,o.account_id,o.fetched_at,g.game_date,g.kind,g.scope,g.source_game_key
FROM result_snapshots r JOIN observations o USING(observation_id) JOIN games g USING(game_id)
WHERE r.subject_kind='self' AND o.collection='history'
AND o.run_id=(SELECT max(sc.run_id) FROM sync_collections sc JOIN sync_runs sr USING(run_id)
 WHERE sc.collection='history' AND sc.status='complete' AND sr.account_id=o.account_id);
-- Every fetch is an observation. Repeated payload bytes reuse a blob, preserving
-- A -> B -> A changes. Replays of one observation are idempotent; a new observation
-- is NOT a new gameplay attempt. Import each response atomically with its models.
-- History cursors paginate; do not assume they are durable incremental watermarks.
-- Use source_pointer as a JSON pointer; raw bytes preserve unknown and absent fields.
-- Redact credential/invite fields before persistence and record the redacted paths.
-- Model/parser upgrades rebuild from raw observations. No analysis cache.

CREATE VIEW current_self_rounds AS
SELECT c.account_id,c.game_date,c.kind,c.scope,c.source_game_key,c.result_id,
 r.round_number,r.raw_answer,r.canonical_answer,r.display_answer,r.tier,r.score,c.observation_id
FROM current_self_results c JOIN round_results r USING(result_id);
CREATE VIEW latest_friend_boards AS
SELECT b.*,o.account_id,o.fetched_at FROM friend_boards b JOIN observations o USING(observation_id)
WHERE NOT EXISTS (
 SELECT 1 FROM friend_boards n JOIN observations no USING(observation_id)
 WHERE no.account_id=o.account_id AND n.game_date=b.game_date
 AND (no.fetched_at>o.fetched_at OR (no.fetched_at=o.fetched_at AND no.observation_id>o.observation_id))
);
CREATE VIEW raw_payload_metadata AS
SELECT payload_id,account_id,sha256,media_type,length(body) AS byte_count,redacted_paths_json
FROM raw_payloads;
