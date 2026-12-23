"""Outside proof of when forecasts were locked. Same approach as the agent-audit-ledger project.

After each run, the newest record's hash is added to proof/anchors.jsonl. Every hash covers the record before it, so
that one line covers every record so far. Once the file is pushed to GitHub, rebuilding the past no longer matches it.
The proof counts from the moment of the push, not from the times written in the file. Nothing here commits or pushes.
"""
import json

from . import config, db, ledger


def read(path=None):
    """Every anchor as (line number, seq, hash); seq is None for a line that cannot be read."""
    path = path or config.ANCHOR_PATH
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines() if path.exists() else [], 1):
        if line.strip():
            try:
                d = json.loads(line)
                out.append((n, int(d["seq"]), str(d["entry_hash"])))
            except (ValueError, KeyError, TypeError):
                out.append((n, None, ""))
    return out


def problems(con, path=None):
    """Anchors that no longer match the ledger. Empty if every anchored record is still there, unchanged."""
    hashes, out = {r["seq"]: r["hash"] for r in con.execute("SELECT seq, hash FROM ledger")}, []
    for n, seq, value in read(path):
        if seq is None:
            out.append(f"anchor line {n} cannot be read")
        elif seq not in hashes:
            out.append(f"anchored record {seq} is missing from the database")
        elif hashes[seq] != value:
            out.append(f"anchored record {seq} has a different hash now")
    return out


def write(con, path=None, proof=None):
    """Add the newest record's hash. Returns the new line, or None if there is nothing new to anchor."""
    path = path or config.ANCHOR_PATH
    bad = ledger.verify(con, proof) + problems(con, path)
    if bad:
        raise RuntimeError("not anchoring, the ledger check failed: " + "; ".join(bad[:3]))
    head = con.execute("SELECT seq, recorded_at, hash FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
    done = read(path)
    if head is None or (done and done[-1][1] == head["seq"]):
        return None
    line = {"seq": head["seq"], "entry_hash": head["hash"], "ts": head["recorded_at"],
            "anchored_at": db.utcnow().isoformat()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n")
    return line
