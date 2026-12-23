import contextlib
import sys
from datetime import date, datetime

import pytest
import requests

from forecaster import config, daily, db, games, ledger, llm, lmstudio, outcomes

NINE = datetime(2026, 12, 22, 9, 5)


@pytest.fixture
def day(monkeypatch):
    """A stand-in PC: change `pc` to start a game, cut the internet or break LM Studio."""
    con = db.connect(":memory:")
    pc = {"game": None, "online": True, "lm": None, "checks": 0, "collects": 0, "asked": [], "settled": 0, "during": None, "said": [], "unloaded": 0}

    @contextlib.contextmanager
    def model(say):
        if pc["lm"]:
            raise pc["lm"]
        try:
            yield pc.get("slow")
        finally:
            pc["unloaded"] += 1

    def check(con):
        pc["checks"] += 1
        return [], [], []

    def collect(con):
        pc["collects"] += 1
        return ("summary",)

    def forecast(con, n, say, ask):
        pc["asked"].append(n)
        for _ in range(n):
            if pc["during"]:
                what = pc["during"].pop(0)
                if what:
                    raise what
            if pc["settled"]:
                pc["settled"] -= 1
                continue
            i = con.execute("SELECT count(*) FROM ledger").fetchone()[0]
            ledger.append(con, [("forecast", {"origin": "auto", "version": v, "question": {"source": "s", "source_id": f"q{i}"}}) for v in ("v3", "v1", "v4")])
    monkeypatch.setattr(games, "running", lambda: pc["game"])
    monkeypatch.setattr(daily, "online", lambda: pc["online"])
    monkeypatch.setattr(lmstudio, "model", model)
    monkeypatch.setattr(outcomes, "check", check)
    monkeypatch.setattr(daily, "collect", collect)
    monkeypatch.setattr(daily, "forecast", forecast)
    pc["go"] = lambda now=NINE: daily.run(con, pc["said"].append, now)
    pc["row"] = lambda d="2026-12-22": con.execute("SELECT * FROM daily_runs WHERE day=?", (d,)).fetchone()
    pc["questions"] = lambda: daily.locked_since(con, 0)
    pc["failures"] = lambda: [r[0] for r in con.execute("SELECT error FROM failures")]
    return pc


def test_five_questions_once_a_day_however_often_it_is_started(day):
    assert [day["go"]() for _ in range(4)] == ["done"] * 4
    assert (day["questions"](), day["checks"], day["collects"], day["asked"]) == (5, 1, 1, [5])
    assert day["go"](datetime(2026, 12, 23, 8, 59)) == "done" and day["questions"]() == 5     # still the same day's run
    assert day["go"](datetime(2026, 12, 23, 9, 0)) == "done" and day["questions"]() == 10


def test_a_run_missed_in_the_morning_still_happens_after_midnight():
    assert daily.day_of(datetime(2026, 12, 23, 1, 0)) == date(2026, 12, 22)
    assert daily.day_of(datetime(2026, 12, 23, 9, 0)) == date(2026, 12, 23)


def test_waits_for_a_game_but_checks_results_and_logs_the_wait_once(day):
    day["game"] = "RocketLeague"
    assert [day["go"]() for _ in range(3)] == ["waiting"] * 3
    assert day["questions"]() == 0 and day["checks"] == 1
    assert sum("RocketLeague" in s for s in day["said"]) == 1
    day["game"] = None
    assert day["go"]() == "done" and day["questions"]() == 5 and day["checks"] == 1


@pytest.mark.parametrize("stop", [daily.GameStarted("cs2"), RuntimeError("boom"), daily.ModelGone("gone")])
def test_interrupted_run_keeps_what_is_locked_unloads_and_finishes_the_rest_later(day, stop):
    day["during"] = [None, None, stop]
    assert day["go"]() == "waiting" and day["questions"]() == 2 and day["unloaded"] == 1
    assert day["go"]() == "done" and day["questions"]() == 5
    assert day["asked"] == [5, 3] and day["collects"] == 1


def test_a_run_cut_off_by_a_shutdown_is_picked_up_again(day):
    day["during"] = [None, KeyboardInterrupt()]
    with pytest.raises(KeyboardInterrupt):
        day["go"]()
    assert day["row"]()["status"] == "running"
    assert day["go"]() == "done" and day["questions"]() == 5


def test_lm_studio_failure_skips_the_day_with_a_clear_error_and_no_forecast(day):
    day["lm"] = lmstudio.CannotStart("the model file is missing")
    assert day["go"]() == "skipped" and day["questions"]() == 0
    assert "LM Studio could not start: the model file is missing" in day["row"]()["note"] and day["failures"]() == ["the model file is missing"]
    day["lm"] = None
    assert day["go"]() == "skipped" and day["questions"]() == 0     # that run is skipped, not retried
    assert day["go"](datetime(2026, 12, 23, 9, 0)) == "done"


def test_gives_up_after_repeated_errors_and_logs_every_one(day):
    day["during"] = [RuntimeError(str(i)) for i in range(5)]
    assert [day["go"]() for _ in range(4)] == ["waiting", "waiting", "failed", "failed"]
    assert len(day["failures"]()) == 3


def test_a_damaged_record_stops_the_run_and_is_not_retried(day):
    day["during"] = [SystemExit("Stopped: the permanent record failed its check.")]
    assert day["go"]() == "stopped" == day["go"]() and "failed its check" in day["row"]()["note"]


def test_settled_questions_are_replaced_but_not_forever(day):
    day["settled"] = 2
    assert day["go"]() == "done" and day["asked"] == [5, 2] and day["questions"]() == 5
    day["settled"] = 99
    assert day["go"](datetime(2026, 12, 23, 9)) == "done" and day["asked"][2:] == [5] * config.DAILY_ROUNDS
    assert "0 of 5" in day["row"]("2026-12-23")["note"] and "Not enough" in day["row"]("2026-12-23")["note"]


def test_no_internet_means_try_again(day):
    day["online"] = False
    assert day["go"]() == "waiting" and day["row"]() is None and day["checks"] == 0
    day["online"] = True
    assert day["go"]() == "done"


def test_missed_and_unfinished_days_stay_on_record(day):
    day["go"]()
    day["game"] = "x"
    day["go"](datetime(2026, 12, 23, 10))
    day["game"] = None
    day["go"](datetime(2026, 12, 26, 10))
    assert [day["row"](f"2026-12-{d}")["status"] for d in (22, 23, 24, 25, 26)] == ["done", "missed", "missed", "missed", "done"]
    assert "a game is running" in day["row"]("2026-12-23")["note"] and "PC was off" in day["row"]("2026-12-24")["note"]
    assert day["questions"]() == 10     # missed days are not made up in bulk


def test_two_runs_never_overlap(day):
    with daily.only_one() as first:
        assert first and day["go"]() == "busy"
    assert day["go"]() == "done"


def test_ask_gives_way_to_games_and_tells_a_crash_from_a_bad_reply(monkeypatch):
    monkeypatch.setattr(games, "running", lambda: "cs2")
    with pytest.raises(daily.GameStarted):
        daily.careful_ask(None, "", 1)
    monkeypatch.setattr(games, "running", lambda: None)
    for error, seen in ((requests.ConnectionError("refused"), daily.ModelGone), (requests.HTTPError("500"), requests.HTTPError)):
        monkeypatch.setattr(llm, "ask", lambda *_, e=error: (_ for _ in ()).throw(e))
        with pytest.raises(seen):
            daily.careful_ask(None, "", 1)
    assert not issubclass(daily.StopNow, Exception)     # the forecaster counts any Exception as a failed reply


@pytest.mark.parametrize("path,game", [
    (r"C:\Program Files (x86)\Steam\steamapps\common\Some Game\game.exe", True),
    (r"C:\Users\u\AppData\Local\Roblox\Versions\version-1\RobloxPlayerBeta.exe", True),
    (r"C:\Program Files\Epic Games\rocketleague\Binaries\Win64\RocketLeague.exe", True),
    (r"D:\Odd Place\known.exe", True),
    (r"C:\Users\u\AppData\Local\Epic Games\Launcher\EpicGamesLauncher.exe", False),
    (r"C:\Program Files (x86)\Epic Games\Launcher\Portal\Binaries\Win64\EpicGamesLauncher.exe", False),
    (r"C:\Riot Games\Riot Client\RiotClientServices.exe", False),
    (r"C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine\wallpaper64.exe", False),
    (r"C:\Program Files (x86)\Steam\steam.exe", False),
    (r"C:\Program Files\Microsoft\Edge\msedge.exe", False)])
def test_what_counts_as_a_game(path, game):
    assert games.looks_like_a_game(path, {r"d:\odd place\known.exe"}) is game


@pytest.fixture
def lm(monkeypatch):
    state = {"on": True, "loaded": set(), "calls": [], "broken": None}

    def lms(*args, limit=30):
        state["calls"].append(args)
        if state["broken"] == args[0]:
            raise lmstudio.CannotStart(f"{args[0]} broke")
        if args[:2] == ("server", "start"):
            state["on"] = True
        if args[0] == "load":
            state["loaded"].add(args[1])
        if args[0] == "unload":
            state["loaded"].discard(args[1])
        return "Notice\n[" + ",".join(f'{{"identifier": "{x}"}}' for x in state["loaded"]) + "]"
    monkeypatch.setattr(lmstudio, "lms", lms)
    monkeypatch.setattr(lmstudio, "server_on", lambda: state["on"])
    monkeypatch.setattr(lmstudio, "answers", lambda: True)
    monkeypatch.setattr(lmstudio, "slow", lambda: None)
    state["did"] = lambda: [a[0] if a[0] != "server" else a[1] for a in state["calls"] if a[0] != "ps"]
    return state


def test_model_already_loaded_stays_loaded(lm):
    lm["loaded"] = {config.LLM_MODEL}
    with lmstudio.model(lambda *_: None):
        pass
    assert lm["did"]() == [] and lm["loaded"] == {config.LLM_MODEL}


def test_what_the_run_started_is_stopped_even_after_an_error(lm):
    lm["on"] = False
    with pytest.raises(daily.GameStarted), lmstudio.model(lambda *_: None):
        raise daily.GameStarted("x")
    assert lm["did"]() == ["start", "load", "unload", "stop"]


def test_only_this_programs_copy_is_unloaded(lm):
    lm["loaded"] = {"someone-elses-model"}
    with lmstudio.model(lambda *_: None):
        pass
    assert lm["loaded"] == {"someone-elses-model"} and "stop" not in lm["did"]()


def test_a_model_that_will_not_load_is_a_clear_error(lm):
    lm["broken"] = "load"
    with pytest.raises(lmstudio.CannotStart, match="load broke"), lmstudio.model(lambda *_: None):
        pytest.fail("must not get this far")


def test_lms_commands_have_a_time_limit_and_report_failures(monkeypatch):
    monkeypatch.setattr(lmstudio, "find_lms", lambda: sys.executable)
    with pytest.raises(lmstudio.CannotStart, match="within 1 seconds"):
        lmstudio.lms("-c", "import time; time.sleep(20)", limit=1)
    with pytest.raises(lmstudio.CannotStart, match="no such model"):
        lmstudio.lms("-c", "import sys; sys.exit('no such model')")
    assert lmstudio.lms("-c", "print('fine')") == "fine"


def test_the_pc_is_kept_awake_only_while_the_run_works(day, monkeypatch):
    calls = []
    monkeypatch.setattr(daily.ctypes.windll.kernel32, "SetThreadExecutionState", calls.append)
    day["during"] = [RuntimeError("boom")]
    day["go"]()
    assert calls == [0x80000001, 0x80000000]


def test_a_slow_graphics_card_is_reported_with_the_fix_but_does_not_stop_the_run(day):
    day["slow"] = "The AI is running slowly. Choose Restart."
    assert day["go"]() == "done" and day["questions"]() == 5
    assert day["row"]()["note"] == "5 of 5 questions locked. The AI is running slowly. Choose Restart."


@pytest.mark.parametrize("seconds, warns", [(1.3, False), (3.9, False), (15, True)])
def test_only_a_card_far_below_normal_speed_counts_as_slow(monkeypatch, seconds, warns):
    clock = iter([100.0, 100.0 + seconds])

    class Reply:
        raise_for_status = staticmethod(lambda: None)
        json = staticmethod(lambda: {"usage": {"completion_tokens": 40}})
    monkeypatch.setattr(lmstudio.requests, "post", lambda *a, **k: Reply)
    monkeypatch.setattr(lmstudio.time, "monotonic", lambda: next(clock))
    warning = lmstudio.slow()
    assert ("3 tokens a second" in warning and "Restart" in warning) if warns else warning is None


def test_a_failed_speed_check_never_stops_the_run(monkeypatch):
    def broken(*a, **k):
        raise lmstudio.requests.ConnectionError("gone")
    monkeypatch.setattr(lmstudio.requests, "post", broken)
    assert lmstudio.slow() is None
