from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path
from typing import Any

from filelock import FileLock
from pydantic import BaseModel, ValidationError

from .contracts import EPOCH, TIERS, Catalog, Completion, Daily, Friends, History, Popularity
from .errors import KrillionError

PARSER_VERSION = "1"
# Server knows exactly which sensitive fields occur in the observed responses.
# Recursive filtering additionally protects common credential fields in new responses.
SECRET_KEYS = {
    "invite",
    "invitelink",
    "token",
    "accesstoken",
    "refreshtoken",
    "idtoken",
    "authorization",
    "cookie",
    "setcookie",
    "unlocktoken",
    "receipt",
}
TABLES = {
    "accounts",
    "sync_runs",
    "sync_collections",
    "observations",
    "games",
    "game_rounds",
    "round_versions",
    "result_snapshots",
    "round_results",
    "friend_boards",
    "friend_entries",
    "answer_sets",
    "accepted_answers",
    "answer_aliases",
    "answer_popularity",
    "current_self_results",
    "current_self_rounds",
    "latest_friend_boards",
}
FUNCTIONS = set(
    "abs avg coalesce count date datetime dense_rank first_value format glob group_concat "
    "hex ifnull instr json json_array json_array_length json_extract json_object json_type "
    "json_valid julianday lag last_value lead length like lower ltrim max min nth_value "
    "ntile nullif percent_rank printf rank replace round row_number rtrim strftime substr "
    "substring sum time total trim typeof unicode unixepoch upper".split()
)


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def pointer(text: str) -> str:
    return text.replace("~", "~0").replace("/", "~1")


def redact(value: Any, path: str = "") -> tuple[Any, list[str]]:
    paths: list[str] = []
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            child = path + "/" + pointer(key)
            if key.lower().replace("_", "").replace("-", "") in SECRET_KEYS:
                paths.append(child)
                result[key] = "[REDACTED]"
            else:
                result[key], found = redact(item, child)
                paths.extend(found)
        return result, paths
    if isinstance(value, list):
        result_list = []
        for index, item in enumerate(value):
            clean, found = redact(item, f"{path}/{index}")
            result_list.append(clean)
            paths.extend(found)
        return result_list, paths
    return value, paths


class Store:
    """One account per local database; short transactional connections, WAL readers."""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve() if not path.is_symlink() else path
        if path.is_symlink():
            raise KrillionError("database_symlink_not_allowed")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with FileLock(str(self.path) + ".init.lock", timeout=5, mode=0o600):
            if not self.path.exists():
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
            with closing(self.connect()) as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 1):
                    raise KrillionError("unsupported_database_version")
                if version == 0:
                    db.executescript(
                        "BEGIN IMMEDIATE;\n"
                        + self.schema()
                        + "\nINSERT INTO accounts VALUES ('local',NULL,NULL);\nCOMMIT;"
                    )
                db.execute("PRAGMA journal_mode=WAL")

    @staticmethod
    def schema() -> str:
        return files("krillion_mcp").joinpath("schema.sql").read_text()

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def bind(self, uid: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT source_user_id FROM accounts WHERE account_id='local'"
            ).fetchone()[0]
            if current is not None and current != uid:
                raise KrillionError("account_mismatch_use_new_data_directory")
            db.execute("UPDATE accounts SET source_user_id=? WHERE account_id='local'", (uid,))

    def start_run(self) -> int:
        with closing(self.connect()) as db, db:
            return int(
                db.execute(
                    "INSERT INTO sync_runs(account_id,started_at,status) VALUES ('local',?,'running')",
                    (utcnow(),),
                ).lastrowid
                or 0
            )

    def finish_run(self, run: int, status: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute(
                "UPDATE sync_runs SET finished_at=?,status=? WHERE run_id=?",
                (utcnow(), status, run),
            )
            if status == "error":
                db.execute(
                    "UPDATE sync_collections SET status='partial',error_code='interrupted' WHERE run_id=? AND status='running'",
                    (run,),
                )

    def collection(
        self, run: int, name: str, status: str, count: int = 0, error: str | None = None
    ) -> None:
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO sync_collections VALUES (?,?,?,?,?) ON CONFLICT(run_id,collection) DO UPDATE SET status=excluded.status,error_code=excluded.error_code,records_seen=excluded.records_seen",
                (run, name, status, error, count),
            )

    def ingest(
        self,
        run: int,
        collection: str,
        resource: str,
        body: bytes,
        *,
        game_id: int | None = None,
        daily: Daily | None = None,
    ) -> tuple[int, BaseModel]:
        """Retain raw on parse failure; never leave half-normalized data."""
        try:
            data = json.loads(body)
        except (ValueError, UnicodeError):
            # Non-JSON may echo request secrets. Do not persist arbitrary error pages.
            raise KrillionError("invalid_json_response") from None
        clean, redactions = redact(data)
        retained = (
            json.dumps(clean, ensure_ascii=False, separators=(",", ":")).encode()
            if redactions
            else body
        )
        failure = False
        with closing(self.connect()) as db, db:
            digest = hashlib.sha256(retained).hexdigest()
            db.execute(
                "INSERT OR IGNORE INTO raw_payloads(account_id,sha256,media_type,body,redacted_paths_json) VALUES ('local',?,'application/json',?,?)",
                (digest, retained, json.dumps(redactions)),
            )
            payload = db.execute(
                "SELECT payload_id FROM raw_payloads WHERE account_id='local' AND sha256=?",
                (digest,),
            ).fetchone()[0]
            previous = db.execute(
                "SELECT observation_id FROM observations WHERE run_id=? AND collection=? AND resource_key=?",
                (run, collection, resource),
            ).fetchone()
            if previous:
                raise KrillionError("observation_already_imported")
            oid = int(
                db.execute(
                    "INSERT INTO observations(account_id,run_id,payload_id,collection,resource_key,fetched_at,http_status,outcome,parser_version) VALUES ('local',?,?,?,?,?,200,'ok',?)",
                    (run, payload, collection, resource, utcnow(), PARSER_VERSION),
                ).lastrowid
                or 0
            )
            db.execute("SAVEPOINT normalize")
            try:
                model: BaseModel
                if collection == "history":
                    model = History.model_validate(clean)
                    for index, record in enumerate(model.records):
                        self._completion(db, oid, record, index)
                    db.execute(
                        "UPDATE observations SET next_cursor=? WHERE observation_id=?",
                        (model.next, oid),
                    )
                elif collection == "friends":
                    model = Friends.model_validate(clean)
                    self._friends(db, oid, model)
                elif collection == "daily":
                    model = Daily.model_validate(clean)
                    self._daily(db, oid, model)
                elif collection == "popularity" and daily is not None:
                    model = Popularity.model_validate(clean)
                    self._popularity(db, oid, model, daily)
                elif collection == "reveal" and game_id is not None:
                    model = Catalog.model_validate(clean)
                    self._catalog(db, oid, model, game_id)
                else:
                    raise ValueError("unsupported collection")
            except (ValidationError, ValueError, KeyError, sqlite3.IntegrityError):
                db.execute("ROLLBACK TO normalize")
                db.execute(
                    "UPDATE observations SET parse_status='failed',parse_error='contract_changed' WHERE observation_id=?",
                    (oid,),
                )
                failure = True
            else:
                db.execute(
                    "UPDATE observations SET parse_status='parsed' WHERE observation_id=?", (oid,)
                )
            db.execute("RELEASE normalize")
        if failure:
            raise KrillionError("contract_changed_raw_retained")
        return oid, model

    @staticmethod
    def _game(
        db: sqlite3.Connection, oid: int, kind: str, scope: str, number: int, day: str | None
    ) -> int:
        db.execute(
            "INSERT OR IGNORE INTO games(kind,scope,source_game_key,game_date,first_observation_id) VALUES (?,?,?,?,?)",
            (kind, scope, str(number), day, oid),
        )
        return int(
            db.execute(
                "SELECT game_id FROM games WHERE kind=? AND scope=? AND source_game_key=?",
                (kind, scope, str(number)),
            ).fetchone()[0]
        )

    @staticmethod
    def _round(
        db: sqlite3.Connection,
        oid: int,
        gid: int,
        rn: int,
        prompt: str | None,
        source_id: str | None,
        ptr: str,
        version: str | None = None,
    ) -> None:
        db.execute("INSERT OR IGNORE INTO game_rounds VALUES (?,?)", (gid, rn))
        db.execute(
            "INSERT INTO round_versions VALUES (?,?,?,?,?,?,?)",
            (oid, gid, rn, source_id, prompt, version, ptr),
        )

    def _completion(self, db: sqlite3.Connection, oid: int, c: Completion, index: int) -> None:
        day = (
            c.scope
            if c.kind == "daily"
            else (EPOCH + timedelta(days=c.game - 1)).isoformat()
            if c.kind == "archive"
            else None
        )
        gid = self._game(db, oid, c.kind, c.scope, c.game, day)
        ptr = f"/records/{index}"
        key = f"{c.kind}:{c.scope}:{c.game}"
        rid = db.execute(
            "INSERT INTO result_snapshots(observation_id,game_id,source_record_key,subject_kind,subject_key,identity_quality,score,source_version,answers_state,source_pointer) VALUES (?,?,?,'self','local','account',?,?,?,?)",
            (oid, gid, key, c.score, c.version, "available" if c.results else "unknown", ptr),
        ).lastrowid
        for rn, tier in enumerate(c.tiers, 1):
            result = c.results[rn - 1] if c.results else None
            prompt = result.prompt_text if result else c.prompts[rn - 1] if c.prompts else None
            rptr = f"{ptr}/results/{rn - 1}" if result else f"{ptr}/tiers/{rn - 1}"
            self._round(
                db, oid, gid, rn, prompt, result.prompt_id if result else None, rptr, c.version
            )
            db.execute(
                "INSERT INTO round_results VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    rid,
                    gid,
                    rn,
                    result.raw_answer if result else None,
                    result.answer if result else None,
                    result.display_answer if result else None,
                    tier,
                    TIERS[tier],
                    rptr,
                ),
            )

    def _friends(self, db: sqlite3.Connection, oid: int, board: Friends) -> None:
        from datetime import date

        gid = self._game(
            db,
            oid,
            "daily",
            board.date,
            (date.fromisoformat(board.date) - EPOCH).days + 1,
            board.date,
        )
        db.execute(
            "INSERT INTO friend_boards VALUES (?,?,?,?)",
            (oid, board.date, int(board.unlocked), "unknown"),
        )
        for index, friend in enumerate(board.leaderboard):
            state = (
                "available"
                if friend.answers and len(friend.answers) == 7
                else "partial"
                if friend.answers
                else "private_or_unavailable"
            )
            rid = None
            ptr = f"/leaderboard/{index}"
            if friend.score is not None:
                rid = db.execute(
                    "INSERT INTO result_snapshots(observation_id,game_id,source_record_key,subject_kind,subject_key,identity_quality,username,score,answers_state,source_pointer) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        oid,
                        gid,
                        str(index),
                        "self" if friend.self else "friend",
                        "local" if friend.self else "handle:" + friend.username,
                        "account" if friend.self else "handle_only",
                        friend.username,
                        friend.score,
                        state,
                        ptr,
                    ),
                ).lastrowid
                for rn, answer in enumerate(friend.answers or [], 1):
                    rptr = f"{ptr}/answers/{rn - 1}"
                    # Several friends share each prompt; do not overwrite their exact raw text.
                    db.execute("INSERT OR IGNORE INTO game_rounds VALUES (?,?)", (gid, rn))
                    db.execute(
                        "INSERT OR IGNORE INTO round_versions VALUES (?,?,?,?,?,?,?)",
                        (oid, gid, rn, None, answer.prompt, None, rptr + "/prompt"),
                    )
                    db.execute(
                        "INSERT INTO round_results VALUES (?,?,?,?,?,?,?,?,?)",
                        (rid, gid, rn, None, None, answer.answer, answer.tier, answer.score, rptr),
                    )
            db.execute(
                "INSERT INTO friend_entries VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    oid,
                    index,
                    None,
                    friend.username,
                    int(friend.self),
                    friend.rank,
                    friend.score,
                    state,
                    rid,
                    ptr,
                ),
            )

    def _daily(self, db: sqlite3.Connection, oid: int, daily: Daily) -> int:
        gid = self._game(db, oid, "daily", daily.date, daily.day_number, daily.date)
        for rn, p in enumerate(daily.prompts, 1):
            self._round(db, oid, gid, rn, p.text, p.id, f"/prompts/{rn - 1}")
        return gid

    def _popularity(self, db: sqlite3.Connection, oid: int, p: Popularity, daily: Daily) -> None:
        if p.date != daily.date or set(p.prompts) - {x.id for x in daily.prompts}:
            raise ValueError("popularity context mismatch")
        gid = self._game(db, oid, "daily", daily.date, daily.day_number, daily.date)
        db.execute("UPDATE observations SET source_as_of=? WHERE observation_id=?", (p.as_of, oid))
        rows = []
        for rn, prompt in enumerate(daily.prompts, 1):
            db.execute("INSERT OR IGNORE INTO game_rounds VALUES (?,?)", (gid, rn))
            for answer, count in p.prompts.get(prompt.id, {}).items():
                rows.append(
                    (
                        oid,
                        gid,
                        rn,
                        answer,
                        count,
                        f"/prompts/{pointer(prompt.id)}/{pointer(answer)}",
                    )
                )
        db.executemany("INSERT INTO answer_popularity VALUES (?,?,?,?,?,?)", rows)

    def _catalog(self, db: sqlite3.Connection, oid: int, catalog: Catalog, gid: int) -> None:
        # The first-party client joins reveals by trimmed/lowercased prompt text,
        # not array position. Never attach an out-of-order sheet to the wrong round.
        known = db.execute(
            "SELECT v.round_number,v.prompt_text FROM round_versions v "
            "JOIN current_self_results c ON c.observation_id=v.observation_id AND c.game_id=v.game_id "
            "WHERE v.game_id=?",
            (gid,),
        ).fetchall()
        mapping = {
            row["prompt_text"].strip().lower(): row["round_number"]
            for row in known
            if row["prompt_text"] is not None
        }
        incoming = [r.text.strip().lower() for r in catalog.rounds]
        if len(mapping) != 7 or len(set(incoming)) != 7 or set(incoming) != set(mapping):
            raise ValueError("catalog prompt identity mismatch")
        for source_index, r in enumerate(catalog.rounds):
            rn = mapping[r.text.strip().lower()]
            self._round(db, oid, gid, rn, r.text, str(r.round), f"/rounds/{source_index}")
            sid = db.execute(
                "INSERT INTO answer_sets(observation_id,game_id,round_number,completeness,source_pointer) VALUES (?,?,?,'unknown',?)",
                (oid, gid, rn, f"/rounds/{source_index}"),
            ).lastrowid
            for index, a in enumerate(r.answers):
                # Tier points are a documented derivation from the observed client map.
                db.execute(
                    "INSERT INTO accepted_answers VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        sid,
                        index,
                        None,
                        a.answer,
                        a.display_answer,
                        a.tier,
                        TIERS.get(a.tier),
                        int(a.tier == "krillion") if a.tier in TIERS else None,
                        json.dumps(a.model_extra or {}),
                        f"/rounds/{source_index}/answers/{index}",
                    ),
                )
                db.executemany(
                    "INSERT INTO answer_aliases VALUES (?,?,?,?)",
                    ((sid, index, ai, alias) for ai, alias in enumerate(a.aliases or [])),
                )

    def status(self) -> dict[str, Any]:
        with closing(self.connect()) as db:
            run = db.execute(
                "SELECT run_id,started_at,finished_at,status FROM sync_runs ORDER BY run_id DESC LIMIT 1"
            ).fetchone()
            streams = (
                db.execute(
                    "SELECT collection,status,error_code,records_seen FROM sync_collections WHERE run_id=?",
                    (run["run_id"],),
                ).fetchall()
                if run
                else []
            )
            return {
                "schema_version": 1,
                "last_run": dict(run) if run else None,
                "collections": [dict(x) for x in streams],
                "counts": {
                    table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608 -- fixed internal table list
                    for table in (
                        "current_self_results",
                        "friend_entries",
                        "accepted_answers",
                        "answer_popularity",
                    )
                },
            }

    def query(self, sql: str, params: list[Any], limit: int = 200) -> dict[str, Any]:
        if len(sql) > 20000 or not 1 <= limit <= 1000 or len(params) > 100:
            raise KrillionError("query_limit_exceeded")
        deadline = time.monotonic() + 2
        instructions = 0

        def progress() -> int:
            nonlocal instructions
            instructions += 1000
            return int(instructions > 2_000_000 or time.monotonic() > deadline)

        def authorize(
            action: int, arg1: str | None, arg2: str | None, db: str | None, source: str | None
        ) -> int:
            if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
                return sqlite3.SQLITE_OK
            if (
                action == sqlite3.SQLITE_READ
                and (db == "main" or (db is None and arg2 == ""))
                and arg1 in TABLES
            ):
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in FUNCTIONS:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        try:
            with closing(
                sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=1)
            ) as db:
                db.execute("PRAGMA query_only=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 65536)
                db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 20000)
                db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 100)
                db.set_authorizer(authorize)
                db.set_progress_handler(progress, 1000)
                cursor = db.execute(sql, params)
                columns = [d[0] for d in cursor.description or []]
                rows: list[list[Any]] = []
                size = 0
                truncated = False
                for row in cursor:
                    if len(rows) == limit:
                        truncated = True
                        break
                    values = list(row)
                    size += len(json.dumps(values, ensure_ascii=False).encode())
                    if size > 131072:
                        truncated = True
                        break
                    rows.append(values)
                return {
                    "columns": columns,
                    "rows": rows,
                    "truncated": truncated,
                    "row_count": len(rows),
                }
        except (sqlite3.Error, TypeError, ValueError, OverflowError):
            raise KrillionError("query_rejected_or_budget_exceeded") from None
