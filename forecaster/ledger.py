"""The permanent record. Entries can only be added, and each one carries a hash that covers the entry before it.

An entry is a complete JSON document, so a new forecast version, a "deep" mode or the user's own questions need no
change to old entries. The database blocks edits and deletes. The owner of a PC can always get around that, so
proof/hashes.csv holds a copy of every hash: once it is published, any later change to the past can be detected.
"""
import csv
import hashlib
import json

from . import config, db

FIRST = "0" * 64
SCHEMA = """
CREATE TABLE IF NOT EXISTS ledger(
  seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, recorded_at TEXT NOT NULL, payload TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL UNIQUE);
CREATE TRIGGER IF NOT EXISTS ledger_no_update BEFORE UPDATE ON ledger
  BEGIN SELECT RAISE(ABORT, 'locked records cannot be edited'); END;
CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON ledger
  BEGIN SELECT RAISE(ABORT, 'locked records cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS ledger_in_order BEFORE INSERT ON ledger
  WHEN NEW.seq IS NOT (SELECT COALESCE(MAX(seq), 0) + 1 FROM ledger)
    OR NEW.prev_hash IS NOT COALESCE((SELECT hash FROM ledger ORDER BY seq DESC LIMIT 1), printf('%064d', 0))
    OR EXISTS (SELECT 1 FROM ledger WHERE hash = NEW.hash)
  BEGIN SELECT RAISE(ABORT, 'locked records can only be added at the end'); END;
"""


def digest(seq, kind, recorded_at, payload, prev_hash):
    return hashlib.sha256("\n".join((str(seq), kind, recorded_at, prev_hash, payload)).encode("utf-8")).hexdigest()


def append(con, entries):
    """Add [(kind, dict)] together: either all are recorded or none. Returns the new sequence numbers."""
    con.commit()
    con.execute("BEGIN IMMEDIATE")
    try:
        last = con.execute("SELECT seq, hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
        seq, prev = (last["seq"], last["hash"]) if last else (0, FIRST)
        at, added = db.utcnow().isoformat(), []
        for kind, data in entries:
            seq += 1
            payload = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            this = digest(seq, kind, at, payload, prev)
            con.execute("INSERT INTO ledger VALUES(?,?,?,?,?,?)", (seq, kind, at, payload, prev, this))
            prev = this
            added.append(seq)
        con.commit()
        return added
    except BaseException:
        con.rollback()
        raise


def entries(con, kind=None):
    """Every record, oldest first, as dicts with seq, recorded_at and hash added."""
    rows = con.execute("SELECT * FROM ledger WHERE ? IS NULL OR kind = ? ORDER BY seq", (kind, kind))
    return [{**json.loads(r["payload"]), "seq": r["seq"], "recorded_at": r["recorded_at"], "hash": r["hash"]}
            for r in rows]


def _read_proof(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [(int(r["seq"]), r["hash"]) for r in csv.DictReader(f)]


def verify(con, proof=None):
    """Recompute every hash and compare with the published copy. Returns a list of problems, empty if all is well."""
    proof = proof or config.PROOF_PATH
    problems, prev, hashes = [], FIRST, {}
    for expected, r in enumerate(con.execute("SELECT * FROM ledger ORDER BY seq"), 1):
        if r["seq"] != expected:
            problems.append(f"record {expected} is missing")
            break
        if r["prev_hash"] != prev:
            problems.append(f"record {r['seq']} does not follow the one before it")
        if digest(r["seq"], r["kind"], r["recorded_at"], r["payload"], r["prev_hash"]) != r["hash"]:
            problems.append(f"record {r['seq']} was changed after it was locked")
        prev = hashes[r["seq"]] = r["hash"]
    for seq, value in _read_proof(proof):
        if hashes.get(seq) != value:
            problems.append(f"record {seq} does not match {proof.name}" if seq in hashes
                            else f"record {seq} is in {proof.name} but not in the database")
    return problems


def write_proof(con, proof=None):
    """Append new hashes to the proof file. Refuses if the past no longer matches, instead of papering over it."""
    proof = proof or config.PROOF_PATH
    problems = verify(con, proof)
    if problems:
        raise RuntimeError("ledger check failed: " + "; ".join(problems[:3]))
    done = len(_read_proof(proof))
    rows = con.execute("SELECT seq, kind, recorded_at, hash FROM ledger WHERE seq > ? ORDER BY seq", (done,)).fetchall()
    proof.parent.mkdir(exist_ok=True)
    new_file = not proof.exists()
    with proof.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        if new_file:
            w.writerow(["seq", "kind", "recorded_at", "hash"])
        w.writerows(tuple(r) for r in rows)
