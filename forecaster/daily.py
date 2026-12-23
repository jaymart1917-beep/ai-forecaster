"""The daily run. Windows starts this every 5 minutes; it does nothing unless the day's work is due and unfinished.

That one rule covers missed runs, games and restarts: whatever stopped the work, the next start picks it up.
A "day" runs from DAILY_HOUR to DAILY_HOUR, so a run missed at 9:00 can still happen at 1:00 the next morning.
"""
import ctypes
import msvcrt
from contextlib import contextmanager
from datetime import datetime, timedelta

import requests

from . import config, db, games, ledger, llm, lmstudio, outcomes, own
from .collect import collect
from .forecast import forecast
from .http import get_json

FINISHED = {"done", "skipped", "failed", "stopped", "missed"}


class StopNow(BaseException):
    """Leave the current question unlocked and stop. Not an Exception, so it is never mistaken for a bad model reply."""


class GameStarted(StopNow):
    pass


class ModelGone(StopNow):
    pass


def day_of(now):
    return (now - timedelta(hours=config.DAILY_HOUR)).date()


def row(con, day):
    return con.execute("SELECT * FROM daily_runs WHERE day=?", (day.isoformat(),)).fetchone()


def note(con, day, status, text):
    done = db.utcnow().isoformat() if status in FINISHED else None
    con.execute("UPDATE daily_runs SET status=?, note=?, finished_at=? WHERE day=?", (status, text, done, day.isoformat()))
    con.commit()


def open_day(con, day):
    """Start a new day, and put on record every earlier day that was not finished or never started."""
    con.execute("UPDATE daily_runs SET status='missed', finished_at=?, note='never finished. Last seen: ' || note"
                " WHERE day<? AND finished_at IS NULL", (db.utcnow().isoformat(), day.isoformat()))
    last = con.execute("SELECT max(day) FROM daily_runs WHERE day<?", (day.isoformat(),)).fetchone()[0]
    gap = datetime.fromisoformat(last).date() + timedelta(days=1) if last else day
    newest = con.execute("SELECT COALESCE(max(seq), 0) FROM ledger").fetchone()[0]
    while gap < day:
        con.execute("INSERT INTO daily_runs(day, status, note, first_seq, finished_at) VALUES(?,'missed','the PC was off or the schedule was not running',?,?)",
                    (gap.isoformat(), newest, db.utcnow().isoformat()))
        gap += timedelta(days=1)
    con.execute("INSERT INTO daily_runs(day, status, note, first_seq) VALUES(?,'waiting','not started yet',?)", (day.isoformat(), newest))
    con.commit()


def locked_since(con, seq):
    return len({outcomes.key(f["question"]) for f in ledger.entries(con, "forecast") if f["seq"] > seq and f["origin"] == "auto"})


def online():
    for url in ("https://gamma-api.polymarket.com/tags/slug/ai", "https://api.manifold.markets/v0/markets?limit=1"):
        try:
            get_json(url, tries=1, timeout=15)
            return True
        except (requests.RequestException, ValueError):
            continue
    return False


def careful_ask(version, user, seed):
    """Ask the model, but give way to a game at once, and never record a crashed LM Studio as failed forecasts."""
    name = games.running()
    if name:
        raise GameStarted(name)
    try:
        return llm.ask(version, user, seed)
    except requests.ConnectionError as e:
        raise ModelGone(repr(e)[:200]) from None


@contextmanager
def awake():
    """Keep Windows from going back to sleep during the run, such as after waking up for it. The screen may still turn off."""
    keep = ctypes.windll.kernel32.SetThreadExecutionState
    keep(0x80000001)        # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    try:
        yield
    finally:
        keep(0x80000000)    # ES_CONTINUOUS alone: back to normal


@contextmanager
def only_one():
    """Yields False if another daily run is busy. Windows frees the lock even if that run crashes."""
    path = config.DB_PATH.with_name("daily.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def run(con, say=print, now=None):
    """Do whatever part of today's work is still due. Returns the day's status."""
    with only_one() as free:
        if not free:
            say("Another daily run is still busy")
            return "busy"
        with awake():
            return _run(con, say, day_of(now or datetime.now()))


def _run(con, say, day):
    today = row(con, day)
    if today and today["status"] in FINISHED:
        return today["status"]
    if not today:
        if not online():        # tried again at the next start. Nothing is recorded, as the day has not begun
            say("No internet yet, will try again")
            return "waiting"
        open_day(con, day)
        say(f"Daily run for {day}")
        fresh, fixed, waiting = outcomes.check(con)     # needs no model, so it goes first even during a game
        for q, result in fresh + fixed:
            say(f"  RESULT {result}: {q['title']}")
        say(f"Outcomes: {len(fresh)} new, {len(fixed)} corrected, {len(waiting)} waiting")
        today = row(con, day)

    def wait(why):
        if today["note"] != why:
            say(f"Waiting: {why}")
        note(con, day, "waiting", why)
        return "waiting"

    def finish(status, text):
        n = locked_since(con, today["first_seq"])
        note(con, day, status, f"{n} of {config.DAILY_FORECASTS} questions locked. {text}".strip())
        say(f"{status.upper()}: {row(con, day)['note']}")
        return status

    game = games.running()
    if game:
        return wait(f"a game is running ({game})")
    if not online():
        return wait("no internet")
    note(con, day, "running", "in progress")
    slow = None
    try:
        with lmstudio.model(say) as slow:
            if slow:
                note(con, day, "running", f"in progress. {slow}")
            if not today["collected"]:
                say("Questions: " + collect(con)[-1])
                con.execute("UPDATE daily_runs SET collected=1 WHERE day=?", (day.isoformat(),))
                con.commit()
            for _ in range(config.DAILY_ROUNDS):        # a question found to be settled is replaced by another
                left = config.DAILY_FORECASTS - locked_since(con, today["first_seq"])
                if left <= 0:
                    break
                forecast(con, left, say=say, ask=careful_ask)
            try:
                n = own.look_up(con, lambda *row: db.log_failure(con, None, *row), careful_ask)
                if n:
                    say(f"Looked for results of {n} of your own questions")
            except Exception as e:      # the day's forecasts are locked, so this must not spoil the run
                db.log_failure(con, None, "own questions", "looking up results", repr(e)[:300])
        short = locked_since(con, today["first_seq"]) < config.DAILY_FORECASTS
        return finish("done", " ".join(filter(None, ("Not enough suitable questions." if short else "", slow))))
    except GameStarted as e:
        return wait(f"a game was started ({e}), so the run stopped")
    except lmstudio.CannotStart as e:
        db.log_failure(con, None, "LM Studio", f"daily run {day}", str(e))
        return finish("skipped", f"LM Studio could not start: {e}")
    except SystemExit as e:         # the permanent record failed its check
        db.log_failure(con, None, "record check", f"daily run {day}", str(e))
        return finish("stopped", str(e))
    except (Exception, ModelGone) as e:
        db.log_failure(con, None, "daily run", str(day), repr(e)[:500])
        tries = today["tries"] + 1
        con.execute("UPDATE daily_runs SET tries=? WHERE day=?", (tries, day.isoformat()))
        if tries >= config.DAILY_TRIES:
            return finish("failed", f"Gave up after {tries} errors. Last: {e!r}"[:400])
        return wait(f"error {tries} of {config.DAILY_TRIES}, will try again: {e!r}"[:400])
