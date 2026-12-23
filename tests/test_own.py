import contextlib
import json
from datetime import date, datetime, timedelta, timezone

import pytest

import app
from forecaster import anchor, daily, db, evidence, forecast as f, ledger, llm, lmstudio, outcomes, own, scoring, view
from forecaster.history import BaseRate
from forecaster.news import Article

TODAY = date(2026, 12, 22)


def version(question="Will Acme open a store by March 31, 2027?", deadline="2027-03-31", decided="Acme's website lists an open store by the deadline."):
    return {"question": question, "deadline": deadline, "decided_by": decided, "scored": "YES if it opens, NO if not."}


def reply(*versions, clear=False, scored=True, condition=""):
    return json.dumps({"clear": clear, "can_be_scored": scored, "condition": condition, "versions": list(versions)}), 1.0


def form(**changes):
    return {"approved": True, "original": "acme store?", "question": "Will Acme open a store by March 31, 2099?", "deadline": "2027-03-31",
            "decided_by": "Acme's website lists an open store by the deadline.", "condition": "", "opinion": False, "own_prediction": None, **changes}


# --- wording ---

def test_offers_three_different_versions_and_asks_again_until_it_has_them():
    replies = [reply(version(), version(), version(deadline="2020-01-01")),
               reply(version("Will Acme open two stores by June 30, 2027?", "2027-06-30"), version("Will Acme hire staff by May 1, 2027?", "2027-05-01"), version())]
    s = own.suggest("Will Acme open a store?", TODAY, lambda *_: replies.pop(0))
    assert len({v["question"] for v in s["versions"]}) == 3 and not s["clear"] and not replies


@pytest.mark.parametrize("bad", [
    version(deadline="soon"), version("Will Acme open a store by December 1, 2026?", "2026-12-01"), version(deadline="2027-04-30"),
    version("Will Acme open a store?"), version(decided="Obvious.")])
def test_versions_without_a_real_matching_future_deadline_are_dropped(bad):
    assert own.usable(bad, TODAY) and own.suggest("Will Acme open a store?", TODAY, lambda *_: reply(bad, bad, bad))["versions"] == []
    assert own.usable(version(), TODAY) is None


@pytest.mark.parametrize("text,clear", [("Will Acme open a store?", False), ("Will Acme do much better by March 31, 2027?", False),
                                        ("If Acme gets a loan in January, will it open a store?", False),
                                        ("Will Acme open a store by March 31, 2027?", True)])
def test_the_model_cannot_call_a_question_clear_when_it_has_no_date_or_vague_words(text, clear):
    assert own.suggest(text, TODAY, lambda *_: reply(version(), clear=True))["clear"] is clear


@pytest.mark.parametrize("change,says", [
    ({"approved": False}, "Approve the wording"), ({"approved": "yes"}, "Approve the wording"), ({"question": "x"}, "full question"),
    ({"decided_by": ""}, "how the outcome is decided"), ({"deadline": ""}, "Pick a deadline"), ({"deadline": "2020-01-01"}, "in the future"),
    ({"deadline": "2090-01-01"}, "at most 5 years"), ({"own_prediction": 101}, "between 0 and 100"), ({"own_prediction": "50"}, "between 0 and 100")])
def test_nothing_is_forecast_without_approval_and_complete_wording(change, says, now):
    with pytest.raises(own.Refused, match=says):
        own.build(form(**change), now)


# --- forecasting ---

@pytest.fixture
def world(monkeypatch, now):
    con = db.connect()
    clock = {"now": now}
    a = Article("https://z.test", "NPR", "Acme plans a store", "s", now, now)
    monkeypatch.setattr(db, "utcnow", lambda: clock["now"])
    monkeypatch.setattr(f.news, "fetch_feeds", lambda *_: [])
    monkeypatch.setattr(f.news.Gdelt, "search", lambda *_: [])
    monkeypatch.setattr(llm, "model_info", lambda: {"name": "test"})

    class Library:
        blocked = []

        def __init__(self, _now, log, feeds=None):
            self.log = log

        def candidates(self, q):
            return [a]
    monkeypatch.setattr(evidence, "Library", Library)
    seen = {"settled": None}
    monkeypatch.setattr(evidence, "gather", lambda *_: evidence.Evidence([a], BaseRate("No base rate found."), "Weak evidence (1 of 3 sources)", ("NPR",), seen["settled"], None, None, (), ()))

    def ask(v, user, seed):
        d = {k: "Some facts are given above." for k in v.text_fields}
        return json.dumps({**d, **({"leaning": "NO"} if v.leaning else {}), "probability_percent": 20}), 1.0
    seen.update(con=con, clock=clock, ask=ask, go=lambda **c: own.forecast(con, form(**c), lambda *_: None, ask))
    return seen


def test_own_question_is_locked_like_any_other_but_kept_apart(world):
    con = world["con"]
    i = world["go"](own_prediction=70)
    v3, v1, v4 = ledger.entries(con, "forecast")
    assert [(r["version"], r["origin"], r["probability"], r["own_prediction"], r["market"]) for r in (v3, v1, v4)] == [
        (v, "own", 0.2, 0.7, None) for v in ("v3", "v1", "v4")]
    assert v3["asked"]["original"] == "acme store?" and "70" not in v3["prompt"]["user"]
    assert not ledger.verify(con) and anchor.read()[-1][1] == 3
    assert daily.locked_since(con, 0) == 0 and db.load_questions(con) == []       # neither counts as, nor becomes, an automatic one
    world["clock"]["now"] += timedelta(days=1)
    own.confirm(con, i, "YES")
    assert scoring.scored(con, "auto")[0] == [] and len(scoring.scored(con, "own")[0]) == 3
    s = view.scores(con, "own")["own"]
    assert (s["n"], round(s["you"], 2), round(s["ai"], 2), s["label"]) == (1, 0.09, 0.64, "Too early to judge")


def test_a_settled_question_is_explained_and_not_locked(world):
    world["settled"] = "it already happened, according to NPR"
    with pytest.raises(own.Refused, match="according to NPR"):
        world["go"]()
    assert ledger.entries(world["con"]) == []


def test_opinions_are_answered_but_never_scored(world):
    con = world["con"]
    i = world["go"](opinion=True, deadline="", decided_by="")
    c = view.forecasts(con)[0]
    assert (c["probability"], c["result"], c["brier"]) == (0.2, "OPINION", None) and scoring.scored(con, "own")[0] == []
    with pytest.raises(own.Refused, match="opinion"):
        own.confirm(con, i, "YES")
    assert own.due(con, datetime(2099, 1, 1, tzinfo=timezone.utc)) == []


def test_condition_not_met_is_kept_out_of_the_scores(world):
    con = world["con"]
    i = world["go"](condition="Acme gets a loan")
    assert "only counts if the following happens: Acme gets a loan" in ledger.entries(con, "forecast")[0]["prompt"]["user"]
    own.confirm(con, i, "CONDITION_NOT_MET")
    rows, skipped = scoring.scored(con, "own")
    assert rows == [] and {w for _, w in skipped} == {"condition not met"}
    j = world["go"]()
    with pytest.raises(own.Refused, match="no condition"):
        own.confirm(con, j, "CONDITION_NOT_MET")


def test_a_corrected_answer_is_added_beside_the_old_one(world):
    con = world["con"]
    i = world["go"]()
    world["clock"]["now"] += timedelta(days=1)
    own.confirm(con, i, "YES")
    own.confirm(con, i, "YES")
    own.confirm(con, i, "NO")
    first, second = ledger.entries(con, "outcome")
    assert (first["result"], second["result"], second["replaces"]) == ("YES", "NO", first["seq"]) and outcomes.latest(con)[("own", i)]["result"] == "NO"


@pytest.mark.parametrize("got,answer", [
    ({"article": 1, "quote": "Acme plans a store", "answer": "YES"}, "YES"),
    ({"article": 1, "quote": "Acme opened its store", "answer": "YES"}, "UNCLEAR"),         # not in the article
    ({"article": 7, "quote": "Acme plans a store", "answer": "NO"}, "UNCLEAR"),
    ({"article": 0, "quote": "", "answer": "NO"}, "UNCLEAR")])
def test_after_the_deadline_it_suggests_a_result_and_the_user_decides(world, got, answer):
    con = world["con"]
    i = world["go"]()
    ask = lambda *_: (json.dumps(got), 1.0)
    assert own.look_up(con, ask=ask) == 0 and own.due(con) == []       # too early
    world["clock"]["now"] = datetime(2027, 4, 2, tzinfo=timezone.utc)
    assert own.look_up(con, ask=ask) == 1
    assert own.found(con, i)["answer"] == answer and view.due(con)[0]["id"] == i
    assert ledger.entries(con, "outcome") == []         # a suggestion is never recorded as a result
    own.confirm(con, i, "NO")
    assert own.due(con) == [] and ledger.entries(con, "outcome")[0]["decided_by"] == "user"


def test_never_works_at_the_same_time_as_the_daily_run(world, monkeypatch):
    monkeypatch.setattr(lmstudio, "model", lambda *_: contextlib.nullcontext())
    with daily.only_one() as free:
        assert free
        for go in (lambda: own.forecast_when_free(world["con"], form()), lambda: own.suggest_when_free("Will Acme open?"), lambda: own.look_up_when_free(world["con"])):
            with pytest.raises(own.Refused, match="daily run"):
                go()


# --- the app ---

def test_the_app_answers_with_data_or_plain_words(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "ERRORS", tmp_path / "errors.log")
    a = app.Api()
    assert a.home()["data"]["open"] == 0 and a.start_forecast(form(approved=False)) == {"ok": False, "error": "Approve the wording first. Nothing is forecast without your OK."}
    monkeypatch.setattr(view, "home", lambda *_: 1 / 0)
    assert a.home() == {"ok": False, "error": "Something went wrong. The details are in data\\app_errors.log."} and "ZeroDivisionError" in app.ERRORS.read_text()


@pytest.mark.parametrize("url,ok", [("https://example.com/a?b=1", True), ("file:///C:/Windows/system32/calc.exe", False), ("javascript:alert(1)", False), ("https://x.test/ -run", False)])
def test_only_web_links_can_be_opened(monkeypatch, url, ok):
    opened = []
    monkeypatch.setattr(app.webbrowser, "open", opened.append)
    assert app.Api().open_link(url)["ok"] is ok and bool(opened) is ok


def test_the_page_escapes_everything_and_loads_nothing_from_the_internet():
    ui = app.ROOT / "app_ui"
    assert "default-src 'none'" in (ui / "index.html").read_text(encoding="utf-8")
    assert not any("http://" in t or "https://" in t for t in (p.read_text(encoding="utf-8") for p in ui.iterdir()))


def test_detail_shows_the_run_closest_to_the_final_number(world):
    i = world["go"]()
    d = view.detail(world["con"], "own", i)
    assert d["detail"][0]["reasoning"]["status_quo"] == "Some facts are given above." and d["detail"][0]["sources"] == []
    assert view.typical({"probability": .3, "runs": [{"error": None, "probability": .9}, {"error": None, "probability": .35}, {"error": "x", "probability": None}]})["probability"] == .35
    assert view.detail(world["con"], "own", "nope") is None
