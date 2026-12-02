import json
import sqlite3
from contextlib import closing

import pytest
from conftest import completion, daily, friends, history

from krillion_mcp.errors import KrillionError
from krillion_mcp.storage import Store


def ingest_history(store, record=None, status="complete"):
    run = store.start_run()
    store.ingest(run, "history", "/history", history(record))
    store.collection(run, "history", status)
    store.finish_run(run, "success" if status == "complete" else "partial")
    return run


def test_history_revision_and_blob_deduplication(store):
    for tier in ["plankton", "schooler", "plankton"]:
        ingest_history(store, completion(tier))
    assert store.query("SELECT score FROM current_self_results", [])["rows"] == [[70]]
    assert store.query("SELECT count(*) FROM result_snapshots", [])["rows"] == [[3]]
    with closing(store.connect()) as db:
        assert db.execute("SELECT count(*) FROM raw_payloads").fetchone()[0] == 2
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_incomplete_traversal_never_promotes_history(store):
    ingest_history(store, completion("rare"))
    ingest_history(store, completion("plankton"), status="partial")
    assert store.query("SELECT score FROM current_self_results", [])["rows"] == [[420]]
    assert store.query("SELECT count(*) FROM result_snapshots", [])["rows"] == [[2]]


def test_unknown_fields_preserved_and_bad_record_rolls_back_models(store):
    good = completion()
    bad = completion(number=2)
    bad["score"] = 999
    raw = json.dumps({"records": [good, bad], "next": None, "newField": {"value": 17}}).encode()
    run = store.start_run()
    with pytest.raises(KrillionError, match="contract_changed_raw_retained"):
        store.ingest(run, "history", "/history", raw)
    with closing(store.connect()) as db:
        assert db.execute("SELECT body FROM raw_payloads").fetchone()[0] == raw
        assert db.execute("SELECT count(*) FROM result_snapshots").fetchone()[0] == 0
        assert db.execute("SELECT parse_status FROM observations").fetchone()[0] == "failed"


def test_friends_answers_redaction_and_null_score(store):
    run = store.start_run()
    oid, _ = store.ingest(run, "friends", "/friends", json.dumps(friends()).encode())
    rows = store.query(
        "SELECT display_answer,canonical_answer,raw_answer,score FROM round_results ORDER BY round_number",
        [],
    )["rows"]
    assert rows[0] == ["Display 1", None, None, 60]
    assert len(rows) == 7
    assert store.query("SELECT score FROM friend_entries WHERE username='not_played'", [])[
        "rows"
    ] == [[None]]
    with closing(store.connect()) as db:
        raw = db.execute("SELECT body,redacted_paths_json FROM raw_payloads").fetchone()
        assert b"SECRET_INVITE" not in raw[0]
        assert "/profile/invite" in raw[1]
        assert (
            db.execute(
                "SELECT result_id FROM friend_entries WHERE observation_id=? AND entry_number=0",
                (oid,),
            ).fetchone()[0]
            is not None
        )


def test_popularity_is_not_accepted_answer_data(store):
    run = store.start_run()
    _, day = store.ingest(run, "daily", "/today", json.dumps(daily()).encode())
    pop = {"date": daily()["date"], "asOf": "2026-07-16T20:00:00Z", "prompts": {"p1": {"a/b~c": 3}}}
    store.ingest(run, "popularity", "/pop", json.dumps(pop).encode(), daily=day)
    assert store.query("SELECT count(*) FROM accepted_answers", [])["rows"] == [[0]]
    assert store.query("SELECT source_pointer FROM answer_popularity", [])["rows"] == [
        ["/prompts/p1/a~1b~0c"]
    ]


def test_catalog_keeps_designation_aliases_and_metadata(store):
    ingest_history(store)
    body = {
        "rounds": [
            {
                "round": f"p{i}",
                "text": f"Synthetic prompt {i}",
                "answers": [
                    {
                        "answer": f"Gem {i}",
                        "displayAnswer": f"Gem {i}",
                        "tier": "krillion",
                        "aliases": ["alternate"],
                        "familiarity": {"rank": 22},
                    }
                ],
            }
            for i in range(1, 8)
        ]
    }
    run = store.start_run()
    store.ingest(run, "reveal", "/reveal", json.dumps(body).encode(), game_id=1)
    assert store.query(
        "SELECT count(*) FROM accepted_answers WHERE is_krillion=1 AND score=100", []
    )["rows"] == [[7]]
    assert store.query("SELECT count(*) FROM answer_aliases", [])["rows"] == [[7]]


def test_account_binding_cannot_switch(store):
    store.bind("account-one")
    with pytest.raises(KrillionError, match="account_mismatch"):
        store.bind("account-two")


def test_idempotent_observation_and_cross_account_foreign_key(store):
    run = ingest_history(store)
    with pytest.raises(KrillionError, match="already_imported"):
        store.ingest(run, "history", "/history", history())
    with closing(store.connect()) as db:
        db.execute("INSERT INTO accounts VALUES ('other',NULL,NULL)")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE observations SET account_id='other'")


def test_reopen_and_newer_schema_rejection(store):
    Store(store.path)
    with closing(store.connect()) as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(KrillionError, match="unsupported_database_version"):
        Store(store.path)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM games",
        "ATTACH DATABASE ':memory:' AS other",
        "PRAGMA journal_mode=OFF",
        "SELECT load_extension(?)",
        "SELECT readfile(?)",
        "SELECT writefile(?,?)",
        "SELECT * FROM sqlite_master",
        "SELECT body FROM raw_payloads",
        "SELECT * FROM pragma_table_info('games')",
        "SELECT randomblob(100000000)",
        "SELECT 1; DROP TABLE games",
        "CREATE TABLE bad(a)",
        "WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n) SELECT sum(x) FROM n",
    ],
)
def test_sql_sandbox(store, sql):
    with pytest.raises(KrillionError, match="query_rejected"):
        store.query(sql, [])


def test_queries_parameters_windows_and_truncation(store):
    run = store.start_run()
    store.ingest(
        run,
        "history",
        "/history",
        json.dumps(
            {"records": [completion(number=i) for i in range(1, 11)], "next": None}
        ).encode(),
    )
    store.collection(run, "history", "complete")
    assert store.query("SELECT count(*) FROM current_self_results WHERE score>?", [400])[
        "rows"
    ] == [[10]]
    result = store.query(
        "SELECT avg(score) OVER (ORDER BY game_date ROWS 4 PRECEDING) FROM current_self_results",
        [],
        3,
    )
    assert result["rows"] == [[420.0]] * 3
    assert result["truncated"]


def test_successful_empty_history_supersedes_old_snapshot(store):
    ingest_history(store)
    run = store.start_run()
    store.ingest(run, "history", "/history", b'{"records":[],"next":null}')
    store.collection(run, "history", "complete")
    assert store.query("SELECT count(*) FROM current_self_results", [])["rows"] == [[0]]
    assert store.query("SELECT count(*) FROM result_snapshots", [])["rows"] == [[1]]


def test_catalog_secret_redacted_in_raw_and_normalized_extra_fields(store):
    ingest_history(store)
    catalog = {
        "rounds": [
            {
                "round": i,
                "text": f"Synthetic prompt {i + 1}",
                "answers": [
                    {"answer": "Example", "tier": "rare", "access_token": "SHOULD_NOT_PERSIST"}
                ],
            }
            for i in range(7)
        ]
    }
    store.ingest(store.start_run(), "reveal", "/reveal", json.dumps(catalog).encode(), game_id=1)
    with closing(store.connect()) as db:
        assert all(
            b"SHOULD_NOT_PERSIST" not in row[0]
            for row in db.execute("SELECT body FROM raw_payloads")
        )
        assert all(
            "SHOULD_NOT_PERSIST" not in row[0]
            for row in db.execute("SELECT metadata_json FROM accepted_answers")
        )


def test_same_account_different_data_sources_never_replaces_own_history(store):
    ingest_history(store)
    store.ingest(store.start_run(), "friends", "/friends", json.dumps(friends()).encode())
    assert store.query("SELECT count(*) FROM current_self_results", [])["rows"] == [[1]]


def test_query_output_budget_is_explicit(store):
    result = store.query(
        "WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<100) SELECT printf('%02000d',x) FROM n",
        [],
        1000,
    )
    assert result["truncated"]
    assert 0 < len(result["rows"]) < 100


def test_catalog_matches_prompt_identity_not_response_array_order(store):
    ingest_history(store)
    catalog = {
        "rounds": [
            {
                "round": f"p{i}",
                "text": f" Synthetic PROMPT {i} ",
                "answers": [{"answer": f"Gem {i}", "tier": "krillion"}],
            }
            for i in reversed(range(1, 8))
        ]
    }
    store.ingest(store.start_run(), "reveal", "/reveal", json.dumps(catalog).encode(), game_id=1)
    result = store.query(
        "SELECT a.round_number,x.canonical_answer,x.source_pointer FROM answer_sets a JOIN accepted_answers x USING(answer_set_id) ORDER BY a.round_number",
        [],
    )["rows"]
    assert result[0] == [1, "Gem 1", "/rounds/6/answers/0"]
    assert result[-1] == [7, "Gem 7", "/rounds/0/answers/0"]


def test_mismatched_catalog_retained_without_misassigned_answers(store):
    ingest_history(store)
    catalog = {"rounds": [{"round": i, "text": f"Unrelated {i}", "answers": []} for i in range(7)]}
    with pytest.raises(KrillionError, match="contract_changed_raw_retained"):
        store.ingest(
            store.start_run(), "reveal", "/reveal", json.dumps(catalog).encode(), game_id=1
        )
    assert store.query("SELECT count(*) FROM answer_sets", [])["rows"] == [[0]]
