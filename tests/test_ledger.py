import json
import sqlite3

import pytest

from forecaster import db, ledger


@pytest.fixture
def con():
    c = db.connect(":memory:")
    ledger.append(c, [("forecast", {"p": 0.1}), ("forecast", {"p": 0.2})])
    ledger.append(c, [("outcome", {"result": "YES"})])
    return c


@pytest.fixture
def proof(con, tmp_path):
    path = tmp_path / "hashes.csv"
    ledger.write_proof(con, path)
    return path


def unlock(con):
    """What someone with full control of the PC could do."""
    for t in ("ledger_no_update", "ledger_no_delete", "ledger_in_order"):
        con.execute(f"DROP TRIGGER {t}")


def rebuild(con, change):
    """The strongest attack: alter a record, then recompute every hash after it so the chain looks perfect."""
    unlock(con)
    rows, prev = con.execute("SELECT * FROM ledger ORDER BY seq").fetchall(), ledger.FIRST
    for r in rows:
        payload = change(r["seq"], r["payload"])
        h = ledger.digest(r["seq"], r["kind"], r["recorded_at"], payload, prev)
        con.execute("UPDATE ledger SET payload=?, prev_hash=?, hash=? WHERE seq=?", (payload, prev, h, r["seq"]))
        prev = h


@pytest.mark.parametrize("sql", [
    "UPDATE ledger SET payload='{}' WHERE seq=1", "UPDATE ledger SET hash='x'", "DELETE FROM ledger WHERE seq=3",
    "DELETE FROM ledger", "INSERT OR REPLACE INTO ledger SELECT 1, kind, recorded_at, '{}', prev_hash, 'x' FROM ledger WHERE seq=1",
    "REPLACE INTO ledger SELECT 4, kind, recorded_at, payload, (SELECT hash FROM ledger WHERE seq=3), hash FROM ledger WHERE seq=1",
    "INSERT INTO ledger VALUES(9,'forecast','t','{}','x','y')", "INSERT INTO ledger VALUES(4,'forecast','t','{}','wrong','y')"])
def test_database_refuses_edits_deletes_and_replacements(con, sql):
    before = [tuple(r) for r in con.execute("SELECT * FROM ledger")]
    with pytest.raises(sqlite3.IntegrityError, match="locked records"):
        con.execute(sql)
    assert [tuple(r) for r in con.execute("SELECT * FROM ledger")] == before and ledger.verify(con) == []


def test_untouched_record_passes(con, proof):
    assert ledger.verify(con, proof) == []
    assert [e["seq"] for e in ledger.entries(con)] == [1, 2, 3] and len(ledger.entries(con, "forecast")) == 2


def test_edit_behind_the_databases_back_is_detected(con, proof):
    unlock(con)
    con.execute("""UPDATE ledger SET payload='{"p":0.9}' WHERE seq=1""")
    assert "record 1 was changed after it was locked" in ledger.verify(con, proof)


def test_changed_timestamp_is_detected(con, proof):
    unlock(con)
    con.execute("UPDATE ledger SET recorded_at='2020-01-01T00:00:00+00:00' WHERE seq=2")
    assert "record 2 was changed after it was locked" in ledger.verify(con, proof)


def test_removed_middle_and_last_records_are_detected(con, proof):
    unlock(con)
    con.execute("DELETE FROM ledger WHERE seq=3")
    assert ledger.verify(con, proof) == ["record 3 is in hashes.csv but not in the database"]
    con.execute("DELETE FROM ledger WHERE seq=1")
    assert "record 1 is missing" in ledger.verify(con, proof)


def test_fully_recomputed_chain_is_caught_only_by_the_proof_file(con, proof, tmp_path):
    rebuild(con, lambda seq, p: json.dumps({"p": 0.99}) if seq == 1 else p)
    assert ledger.verify(con, tmp_path / "no-proof.csv") == []      # why the proof file needs to be published
    assert "record 1 does not match hashes.csv" in ledger.verify(con, proof)
    with pytest.raises(RuntimeError, match="ledger check failed"):
        ledger.write_proof(con, proof)


def test_proof_file_grows_without_rewriting_and_holds_only_hashes(con, proof):
    before = proof.read_text(encoding="utf-8")
    ledger.append(con, [("forecast", {"title": "secret question"})])
    ledger.write_proof(con, proof)
    ledger.write_proof(con, proof)
    after = proof.read_text(encoding="utf-8")
    assert after.startswith(before) and after.count("\n") == 5 and "secret" not in after


def test_records_locked_together_are_all_or_nothing(con):
    with pytest.raises(ValueError):
        ledger.append(con, [("forecast", {"p": 0.3}), ("forecast", {"p": float("nan")})])
    assert len(ledger.entries(con)) == 3 and ledger.verify(con) == []


def test_new_versions_and_deep_mode_leave_old_records_untouched(con, proof):
    before = [tuple(r) for r in con.execute("SELECT * FROM ledger")]
    ledger.append(con, [("forecast", {"version": "deep-1", "mode": "deep", "extra": {"steps": ["a", "b"], "hours": 2}})])
    assert [tuple(r) for r in con.execute("SELECT * FROM ledger")][:3] == before
    assert ledger.verify(con, proof) == [] and ledger.entries(con)[-1]["extra"]["steps"] == ["a", "b"]


def test_text_survives_exactly(con):
    text = "GPT‑5.6 “quotes” é \n newline"
    ledger.append(con, [("forecast", {"t": text})])
    assert ledger.entries(con)[-1]["t"] == text and ledger.verify(con) == []


def test_defaults_point_at_the_test_folder_not_the_real_record(con, tmp_path):
    ledger.write_proof(con)
    assert (tmp_path / "proof" / "hashes.csv").exists() and ledger.verify(con) == []
    db.connect().close()
    assert (tmp_path / "test.db").exists()
