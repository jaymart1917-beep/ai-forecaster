import json

import pytest

from forecaster import anchor, config, db, ledger
from tests.test_ledger import rebuild, unlock


@pytest.fixture
def con():
    c = db.connect(":memory:")
    ledger.append(c, [("forecast", {"title": "secret question", "p": 0.1}), ("forecast", {"p": 0.2})])
    anchor.write(c)
    return c


def test_anchor_is_one_small_line_with_only_a_hash_and_times(con):
    text = config.ANCHOR_PATH.read_text(encoding="utf-8")
    assert text.count("\n") == 1 and "secret" not in text
    line, head = json.loads(text), ledger.entries(con)[-1]
    assert set(line) == {"seq", "entry_hash", "ts", "anchored_at"}      # same format as agent-audit-ledger
    assert (line["seq"], line["entry_hash"], line["ts"]) == (2, head["hash"], head["recorded_at"])


def test_new_records_add_a_line_and_keep_the_old_ones(con):
    before = config.ANCHOR_PATH.read_text(encoding="utf-8")
    assert anchor.write(con) is None
    ledger.append(con, [("outcome", {"result": "YES"})])
    anchor.write(con)
    after = config.ANCHOR_PATH.read_text(encoding="utf-8")
    assert after.startswith(before) and [s for _, s, _ in anchor.read()] == [2, 3] and anchor.problems(con) == []


def test_empty_ledger_has_nothing_to_anchor():
    assert anchor.write(db.connect(":memory:")) is None and not config.ANCHOR_PATH.exists()


def test_rebuilt_chain_and_removed_records_do_not_match_the_anchor(con):
    rebuild(con, lambda seq, p: json.dumps({"p": 0.99}) if seq == 1 else p)      # an early record, not the anchored one
    assert ledger.verify(con) == [] and anchor.problems(con) == ["anchored record 2 has a different hash now"]
    with pytest.raises(RuntimeError, match="not anchoring"):
        anchor.write(con)
    unlock_again = con.execute("DELETE FROM ledger WHERE seq=2")
    assert unlock_again and anchor.problems(con) == ["anchored record 2 is missing from the database"]


def test_a_broken_chain_is_never_anchored(con):
    unlock(con)
    con.execute("UPDATE ledger SET payload='{}' WHERE seq=1")
    with pytest.raises(RuntimeError, match="record 1 was changed"):
        anchor.write(con)


def test_unreadable_anchor_is_reported(con):
    with config.ANCHOR_PATH.open("a", encoding="utf-8") as f:
        f.write("garbage\n")
    assert anchor.problems(con) == ["anchor line 2 cannot be read"]


def test_only_the_pushed_copy_catches_someone_who_rewrites_every_local_file(con, tmp_path):
    pushed = tmp_path / "from_github.jsonl"
    pushed.write_bytes(config.ANCHOR_PATH.read_bytes())
    rebuild(con, lambda seq, p: json.dumps({"p": 0.99}) if seq == 1 else p)
    config.ANCHOR_PATH.unlink()
    anchor.write(con)
    assert ledger.verify(con) + anchor.problems(con) == []
    assert anchor.problems(con, pushed) == ["anchored record 2 has a different hash now"]
