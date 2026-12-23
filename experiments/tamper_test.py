"""Attack a copy of the real record in every way we could think of, and show what catches it.

Run: .\\.venv\\Scripts\\python.exe experiments\\tamper_test.py      The real files are only read, and checked afterwards.
"""
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forecaster import anchor, config, db, ledger  # noqa: E402

REAL = [config.DB_PATH, config.PROOF_PATH, config.ANCHOR_PATH]
TRIGGERS = ("ledger_no_update", "ledger_no_delete", "ledger_in_order")
EDIT = "UPDATE ledger SET payload = json_set(payload, '$.probability', 0.99) WHERE seq = 1"


def fingerprints():
    return [hashlib.sha256(p.read_bytes()).hexdigest() for p in REAL]


def rebuild(con):
    """Change forecast 1, then recompute every later hash so the chain itself looks perfect."""
    prev = ledger.FIRST
    con.execute(EDIT)
    for r in con.execute("SELECT * FROM ledger ORDER BY seq").fetchall():
        h = ledger.digest(r["seq"], r["kind"], r["recorded_at"], r["payload"], prev)
        con.execute("UPDATE ledger SET prev_hash=?, hash=? WHERE seq=?", (prev, h, r["seq"]))
        prev = h
    con.commit()


def attack(name, action, unlock=True, forge_local_files=False):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        copy, proof, anchors, pushed = (Path(d) / x for x in ("copy.db", "hashes.csv", "anchors.jsonl", "pushed.jsonl"))
        with closing(sqlite3.connect(f"{config.DB_PATH.as_uri()}?mode=ro", uri=True)) as real, \
                closing(sqlite3.connect(copy)) as c:
            real.backup(c)
        for source, target in ((REAL[1], proof), (REAL[2], anchors), (REAL[2], pushed)):
            shutil.copy(source, target)
        with closing(db.connect(copy)) as con:
            if unlock:
                for t in TRIGGERS:
                    con.execute(f"DROP TRIGGER {t}")
            try:
                action(con)
            except sqlite3.IntegrityError as e:
                print(f"{name}\n    BLOCKED by the database: {e}")
                return True
            if forge_local_files:
                proof.unlink()
                anchors.unlink()
                ledger.write_proof(con, proof)
                anchor.write(con, anchors, proof)
            local = ledger.verify(con, proof) + anchor.problems(con, anchors)
            outside = anchor.problems(con, pushed)
        if local:
            print(f"{name}\n    CAUGHT on this PC: {local[0]}")
        elif outside:
            print(f"{name}\n    NOT caught on this PC. CAUGHT by a pushed anchor: {outside[0]}")
        else:
            print(f"{name}\n    NOT CAUGHT")
        return bool(local or outside)


def main():
    before = fingerprints()
    run = lambda *statements: lambda con: [con.execute(s) for s in statements]
    ok = [
        attack("1. Change a locked probability", run(EDIT), unlock=False),
        attack("2. Delete a forecast", run("DELETE FROM ledger WHERE seq = 1"), unlock=False),
        attack("3. Overwrite a forecast with INSERT OR REPLACE", run(
            "INSERT OR REPLACE INTO ledger SELECT seq, kind, recorded_at, '{}', prev_hash, 'x' FROM ledger WHERE seq = 1"),
            unlock=False),
        attack("4. Remove the protection, then change a probability", run(EDIT)),
        attack("5. Remove the protection, then backdate a lock", run(
            "UPDATE ledger SET recorded_at = '2026-12-01T00:00:00+00:00' WHERE seq = 1")),
        attack("6. Remove the protection, then delete the newest forecast", run(
            "DELETE FROM ledger WHERE seq = (SELECT max(seq) FROM ledger)")),
        attack("7. Change a probability and recompute every hash after it", rebuild),
        attack("8. The same, and also rewrite both proof files on this PC", rebuild, forge_local_files=True)]
    same = fingerprints() == before
    con = db.connect()
    clean = ledger.verify(con) + anchor.problems(con) == []
    print(f"\n{sum(ok)} of {len(ok)} attacks blocked or caught. Real files unchanged: {same}. Real record passes: {clean}.")
    sys.exit(not (all(ok) and same and clean))


if __name__ == "__main__":
    main()
