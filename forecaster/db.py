import json
import sqlite3
from datetime import datetime, timezone

from . import config
from .models import Question

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS questions(
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
  source TEXT NOT NULL, source_id TEXT NOT NULL, event_key TEXT NOT NULL,
  title TEXT NOT NULL, criteria TEXT NOT NULL, category TEXT NOT NULL, url TEXT NOT NULL,
  opened_at TEXT, closes_at TEXT NOT NULL, activity REAL NOT NULL, collected_at TEXT NOT NULL,
  UNIQUE(source, source_id));
CREATE TABLE IF NOT EXISTS rejections(
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
  source TEXT NOT NULL, source_id TEXT NOT NULL, title TEXT NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS own_lookups(source_id TEXT PRIMARY KEY, looked_at TEXT NOT NULL, found TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS daily_runs(
  day TEXT PRIMARY KEY, status TEXT NOT NULL, note TEXT NOT NULL, first_seq INTEGER NOT NULL,
  collected INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0, finished_at TEXT);
CREATE TABLE IF NOT EXISTS failures(
  id INTEGER PRIMARY KEY, run_id INTEGER REFERENCES runs(id), at TEXT NOT NULL,
  source TEXT NOT NULL, what TEXT NOT NULL, error TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS articles(
  id INTEGER PRIMARY KEY, url TEXT NOT NULL UNIQUE, source TEXT NOT NULL, title TEXT NOT NULL,
  summary TEXT NOT NULL, published_at TEXT NOT NULL, retrieved_at TEXT NOT NULL);
-- Working copies, never scored. The official record is the append-only ledger table in ledger.py.
CREATE TABLE IF NOT EXISTS drafts(
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
  question_id INTEGER NOT NULL REFERENCES questions(id), created_at TEXT NOT NULL, model TEXT NOT NULL,
  prompt TEXT NOT NULL, status TEXT NOT NULL, probability REAL, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS draft_articles(
  draft_id INTEGER NOT NULL REFERENCES drafts(id), article_id INTEGER NOT NULL REFERENCES articles(id),
  position INTEGER NOT NULL, PRIMARY KEY(draft_id, article_id));
CREATE TABLE IF NOT EXISTS samples(
  id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES drafts(id), n INTEGER NOT NULL, seed INTEGER NOT NULL,
  base_rate TEXT, case_yes TEXT, case_no TEXT, probability REAL, raw TEXT NOT NULL, error TEXT, seconds REAL NOT NULL);
"""


# Columns added after the first drafts were saved. Existing rows are kept as they were.
NEW_COLUMNS = (("drafts", "method", "TEXT NOT NULL DEFAULT 'v1'"), ("samples", "status_quo", "TEXT"),
               ("samples", "leaning", "TEXT"), ("draft_articles", "text_used", "TEXT"),
               ("draft_articles", "retrieved_at", "TEXT"), ("drafts", "extra", "TEXT"), ("samples", "adjustment", "TEXT"))


def utcnow():
    return datetime.now(timezone.utc).replace(microsecond=0)


def connect(path=None):
    con = sqlite3.connect(path or config.DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    from .ledger import SCHEMA as LEDGER_SCHEMA  # imported here because ledger also imports this module
    con.executescript(LEDGER_SCHEMA)
    for table, column, kind in NEW_COLUMNS:
        if column not in {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    return con


def start_run(con, kind):
    run_id = con.execute("INSERT INTO runs(kind, started_at) VALUES(?,?)", (kind, utcnow().isoformat())).lastrowid
    con.commit()  # commit now, so a crashed run still leaves a trace
    return run_id


def finish_run(con, run_id, summary):
    con.execute("UPDATE runs SET finished_at=?, summary=? WHERE id=?", (utcnow().isoformat(), summary, run_id))
    con.commit()


def log_failure(con, run_id, source, what, error):
    con.execute("INSERT INTO failures(run_id, at, source, what, error) VALUES(?,?,?,?,?)",
                (run_id, utcnow().isoformat(), source, what, error))
    con.commit()


def add_rejections(con, run_id, rows):
    con.executemany("INSERT INTO rejections(run_id, source, source_id, title, reason) VALUES(?,?,?,?,?)",
                    [(run_id, *r) for r in rows])


def add_question(con, run_id, q):
    con.execute(
        "INSERT INTO questions(run_id, source, source_id, event_key, title, criteria, category, url, opened_at,"
        " closes_at, activity, collected_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, q.source, q.source_id, q.event_key, q.title, q.criteria, q.category, q.url,
         q.opened_at and q.opened_at.isoformat(), q.closes_at.isoformat(), q.activity, utcnow().isoformat()))


def save_article(con, a):
    con.execute("INSERT OR IGNORE INTO articles(url, source, title, summary, published_at, retrieved_at)"
                " VALUES(?,?,?,?,?,?)", (a.url, a.source, a.title, a.summary, a.published_at.isoformat(),
                                         a.retrieved_at.isoformat()))
    return con.execute("SELECT id FROM articles WHERE url=?", (a.url,)).fetchone()[0]


def save_draft(con, run_id, question_id, model, method, prompt, articles, result, extra=None):
    draft_id = con.execute(
        "INSERT INTO drafts(run_id, question_id, created_at, model, method, prompt, status, probability, note, extra)"
        " VALUES(?,?,?,?,?,?,?,?,?,?)", (run_id, question_id, utcnow().isoformat(), model, method, prompt, result.status,
                                     result.probability, result.note,
                                     json.dumps(extra, ensure_ascii=False) if extra else None)).lastrowid
    for i, a in enumerate(articles, 1):
        con.execute("INSERT INTO draft_articles(draft_id, article_id, position, text_used, retrieved_at) VALUES(?,?,?,?,?)",
                    (draft_id, save_article(con, a), i, a.summary, a.retrieved_at.isoformat()))
    con.executemany(
        "INSERT INTO samples(draft_id, n, seed, status_quo, base_rate, case_yes, case_no, adjustment, leaning, probability, raw, error,"
        " seconds) VALUES(?,?,?,?,?,?,?,?,?,?,?,?, ?)",
        [(draft_id, s.n, s.seed, s.status_quo, s.base_rate, s.case_yes, s.case_no, s.adjustment, s.leaning, s.probability, s.raw,
          s.error, s.seconds) for s in result.samples])
    con.commit()
    return draft_id


def load_questions(con):
    """Collected questions. The user's own are left out, so they are never forecast again as automatic ones."""
    return [Question(r["source"], r["source_id"], r["event_key"], r["title"], r["criteria"], r["category"], r["url"],
                     r["opened_at"] and datetime.fromisoformat(r["opened_at"]),
                     datetime.fromisoformat(r["closes_at"]), r["activity"])
            for r in con.execute("SELECT * FROM questions WHERE source != 'own' ORDER BY id")]
