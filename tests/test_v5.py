import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from forecaster import checks, config, evidence, forecast as f, kinds, llm, news, past, topics, wider
from forecaster.history import BaseRate
from forecaster.models import Question
from forecaster.news import Article
from forecaster.versions import V3, V4, V5

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def question(title, days=5, category="world"):
    return Question("polymarket", "1", "e", title, "rules", category, "", NOW - timedelta(days=9), NOW + timedelta(days=days), 1.0)


# --- kinds of question ---

@pytest.mark.parametrize("title,kind", [
    ("Will there be no change in Fed interest rates after the December 2026 meeting?", "a central bank leaving its rate unchanged"),
    ("Fed emergency rate cut before 2027?", "a central bank changing its rate"),
    ("Will NVIDIA be the largest company in the world by market cap on December 31?", "what ranks first, second or so on"),
    ("Israel x Iran ceasefire continues through December 25?", "something staying as it is"),
    ("Kimberly Powell announced resignation or removal by December 31, 2026?", "someone leaving a job"),
    ("Will Core PCE MoM be 0.2% in November?", "a figure landing on one exact value or in a narrow range"),
    ("Will ISM Manufacturing PMI be between 54.0 and 54.9 in December?", "a figure landing on one exact value or in a narrow range"),
    ("Will the Fear & Greed Index be 76 or above on December 24?", "a figure passing a level"),
    ("Will the 7-day average ship traffic be 46+ on December 31?", "a figure passing a level"),
    ("Will 190+ ships transit the Panama Canal week of December 21?", "a figure passing a level"),
    ("Next GPT Sol (6.3+) released by December 25, 2026?", "a product or document being released"),
    ("GPT-5.5 released by April 23, 2026?", "a product or document being released"),
    ("Will the next Meta model be released on December 23, 2026?", "something happening on one named day"),
    ("Will an AI solve a prize problem before December 31, 2026?", "something happening by a date")])
def test_kind_of_question(title, kind):
    assert kinds.kind_of(title) == kind


def rows(yes, no, title="GPT-{} released by June 30?", days=20):
    closes = NOW - timedelta(days=100)
    return {"fetched_at": NOW.isoformat(), "rows": [
        {"title": title.format(i), "event": str(i), "opened": (closes - timedelta(days=days)).isoformat(), "closes": closes.isoformat(),
         "ended": closes.isoformat(), "yes": int(i < yes)} for i in range(yes + no)]}


def test_starting_point_is_counted_from_the_same_kind_only():
    mixed = rows(10, 40)
    mixed["rows"] += rows(50, 0, "Will {} leave as CEO by June 30?")["rows"]
    b = kinds.starting_point(question("Claude 6 released by December 28?"), NOW, mixed)
    assert (round(b.rate, 6), b.hits, b.cases) == (0.2, 10, 50) and "10 ended in YES (20%)" in b.text and "arket" not in b.text


def test_a_question_that_says_not_is_turned_round():
    q = question("Will Claude 6 not be released by December 28?")
    assert kinds.starting_point(q, NOW, rows(10, 40)).rate == pytest.approx(0.8)
    # and past ones that say 'not' count the other way for a normal question
    assert kinds.starting_point(question("Claude 6 released by December 28?"), NOW, rows(10, 40, "Will GPT-{} not be released by June 30?")).rate == pytest.approx(0.8)


def test_only_questions_still_open_with_as_many_days_left_are_counted():
    late = rows(10, 40)
    for r in late["rows"][:10]:         # these ended YES long before the closing date, so they say nothing about the last 5 days
        r["ended"] = (datetime.fromisoformat(r["closes"]) - timedelta(days=9)).isoformat()
    assert kinds.starting_point(question("Claude 6 released by December 28?"), NOW, late).rate == 0


def test_no_starting_point_from_too_few_questions_or_stories():
    q, same_story = question("Claude 6 released by December 28?"), rows(10, 40)
    for r in same_story["rows"]:
        r["event"] = "one"
    assert kinds.starting_point(q, NOW, rows(5, 20)) is None and kinds.starting_point(q, NOW, same_story) is None
    assert kinds.starting_point(replace(q, closes_at=NOW + timedelta(days=90)), NOW, rows(10, 40)) is None


def test_an_event_that_has_not_happened_in_months_starts_lower():
    past = rows(30, 30, "Thing{} happens by June 30?", days=20)
    past["rows"] += rows(3, 57, "Item{} happens by June 30?", days=100)["rows"]
    q = question("Something else entirely happens by December 28?")
    new, old = (kinds.starting_point(replace(q, opened_at=NOW - timedelta(days=d)), NOW, past) for d in (9, 90))
    assert new.rate > 0.4 > 0.12 > old.rate and "open for more than 2 months by then, 3 did (5%)" in old.text
    own = kinds.starting_point(replace(q, source="own", opened_at=NOW), NOW, past)      # always new, so its age says nothing
    unknown = kinds.starting_point(replace(q, opened_at=None), NOW, past)
    assert own.rate == unknown.rate == pytest.approx(33 / 120) and "had been open" not in own.text


def test_questions_with_similar_wording_count_for_more():
    past = rows(5, 55, "Thing{} happens by June 30?")
    past["rows"] += rows(12, 0, "Volcano number {} erupts in Iceland by June 30?")["rows"]
    alike = kinds.starting_point(question("Another volcano erupts in Iceland by December 28?"), NOW, past)
    other = kinds.starting_point(question("Comet seen over Peru by December 28?"), NOW, past)
    assert alike.rate > 0.6 > 0.3 > other.rate and "Of the 12 with the most similar wording, 12 did." in alike.text


# --- finished questions ---

def finished(**change):
    return {"id": 1, "question": "Claude 5 released by June 30, 2026?", "outcomes": '["Yes", "No"]', "outcomePrices": '["1", "0"]', "tags": [{"slug": "ai"}],
            "description": "This resolves to Yes if the model is made available to the general public by the date above. " * 2, "startDate": "2026-06-01T00:00:00Z",
            "endDate": "2026-06-30T00:00:00Z", "closedTime": "2026-06-20 10:00:00.5+00", "events": [{"id": 7}], **change}


def test_only_final_results_are_kept_and_never_a_price():
    assert past.parse(finished()) == {"title": "Claude 5 released by June 30, 2026?", "event": "7", "opened": "2026-06-01T00:00:00+00:00",
                                      "closes": "2026-06-30T00:00:00+00:00", "ended": "2026-06-20T10:00:00.500000+00:00", "yes": 1}
    for change in ({"outcomePrices": '["0.97", "0.03"]'}, {"closedTime": None}, {"tags": [{"slug": "sports"}]}, {"question": "Bitcoin above $90 on June 30?"}):
        assert past.parse(finished(**change)) is None


def test_old_list_is_used_when_a_new_one_cannot_be_fetched(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "PAST_PATH", tmp_path / "past.json")
    tries, logged = [], []
    monkeypatch.setattr(past, "download", lambda now: tries.append(now) or rows(300, 300)["rows"])
    assert len(past.load(NOW, print)["rows"]) == 600 and len(past.load(NOW + timedelta(days=29), print)["rows"]) == 600 and len(tries) == 1
    monkeypatch.setattr(past, "download", lambda now: 1 / 0)
    assert len(past.load(NOW + timedelta(days=31), lambda *r: logged.append(r))["rows"]) == 600 and "ZeroDivisionError" in logged[0][2]


# --- news about the question ---

def test_names_and_addresses():
    assert topics.names("Will 190+ ships transit the Panama Canal week of December 21?")[0] == "Panama Canal"
    assert topics.names("Will Jensen Huang leave NVIDIA?")[:2] == ["Jensen Huang", "NVIDIA"]
    found = [url for _, url in topics.addresses(question("Will ships transit the Panama Canal?", category="economics"))]
    assert "https://gcaptain.com/?s=panama+canal&feed=rss2" in [u.lower() for u in found] and "https://www.theguardian.com/world/panama-canal/rss" in found
    assert len(topics.addresses(question("Will Alpha Beta, Gamma Delta or Epsilon Zeta win?"))) <= topics.MAX_REQUESTS


def test_a_missing_topic_page_is_normal_but_other_failures_are_logged(monkeypatch):
    import requests

    def get(url):
        r = requests.Response()
        r.status_code = 404 if "guardian" in url else 503
        raise requests.HTTPError(response=r)
    monkeypatch.setattr(topics, "get_text", get)
    logged = []
    assert topics.search(question("Will Panama act?"), lambda *r: logged.append(r)) == []
    assert logged and all(who != "Guardian topic" for who, *_ in logged)


def article(title, source="NPR"):
    return Article("https://x.test/" + title.replace(" ", "-"), source, title, "", NOW - timedelta(days=1), NOW)


@pytest.fixture
def shelf(monkeypatch):
    monkeypatch.setattr(news, "fetch_feeds", lambda *_: [article(f"Unrelated story number {w}") for w in ("alpha", "beta", "gamma", "delta")])
    monkeypatch.setattr(evidence, "current_events", lambda now: [])
    monkeypatch.setattr(evidence, "wikipedia", lambda q, now: [])
    monkeypatch.setattr(evidence.official, "articles", lambda *_: [])
    return evidence.Library(NOW, lambda *_: None)


def test_extra_news_reaches_v5_only_and_is_screened(monkeypatch, shelf):
    monkeypatch.setattr(topics, "search", lambda q, log: [article("Panama Canal ships wait longer", "gCaptain"),
                                                          article("Polymarket traders bet on Panama Canal ships", "gCaptain")])
    q = question("Will ships transit the Panama Canal?")
    assert [a.title for a in wider.Library(shelf).candidates(q)] == ["Panama Canal ships wait longer"]
    assert shelf.candidates(q) == [] and [a.title for a, _ in shelf.blocked] == ["Polymarket traders bet on Panama Canal ships"]


# --- starting point and weak evidence ---

@pytest.mark.parametrize("official,expected", [(0.4, 0.4), (None, 0.2)])
def test_official_figures_come_before_similar_questions(monkeypatch, official, expected):
    base = BaseRate("text", rate=official)
    monkeypatch.setattr(evidence, "gather", lambda *_: evidence.Evidence([], base, "Weak evidence (0 of 3 sources)", (), None, None, None, (), ()))
    library = type("L", (), {"starting_point": lambda *_: BaseRate("similar", rate=0.2)})()
    assert wider.gather(question("x"), library, NOW, print, None).base.rate == expected


def test_weak_evidence_moves_the_number_back_towards_the_start():
    assert wider.settle(0.5, 0.5, 0.5) == 0.5 and wider.settle(0.3, 0.1, 0) == 0.3
    assert 0.1 < wider.settle(0.4, 0.1, 0.5) < 0.25 and 0.75 < wider.settle(0.6, 0.9, 0.5) < 0.9
    assert 0 < wider.settle(0.0, 0.0, 0.5) < 0.02


def answer(p):
    return json.dumps({"status_quo": "a", "case_yes": "b [1]", "case_no": "c", "adjustment": "[1] matters", "leaning": "NO", "probability_percent": p})


@pytest.mark.parametrize("label,expected", [("Weak evidence (1 of 3 sources)", wider.settle(0.4, 0.1, 0.5)), ("4 relevant sources", 0.4)])
def test_only_weak_evidence_is_moved_and_the_note_says_so(monkeypatch, label, expected):
    monkeypatch.setattr(f.db, "save_draft", lambda *_: None)
    con = type("C", (), {"execute": lambda *_: type("R", (), {"fetchone": lambda *_: (1,)})()})()
    e = evidence.Evidence([article("News")], BaseRate("It ended YES 1 of 10 times (10%).", rate=0.1), label, ("NPR",), None, None, None, (), ())
    [(v, _, prompt, r)] = f.run_versions(con, 1, question("Will Acme act?"), (V5,), None, {"wider": e}, lambda *_: None, lambda *_: (answer(40), 1.0))
    assert v is V5 and r.probability == expected and "Starting point: 10% chance of YES" in prompt and [s.probability for s in r.samples] == [0.4] * 5
    assert ("40% was moved" in r.note) == label.startswith("Weak")


def test_a_rough_starting_point_is_hidden_from_the_model_and_averaged_in_afterwards(monkeypatch):
    saved = []
    monkeypatch.setattr(f.db, "save_draft", lambda *a: saved.append(a))
    con = type("C", (), {"execute": lambda *_: type("R", (), {"fetchone": lambda *_: (1,)})()})()
    base = BaseRate("Of 100 finished questions 20 ended in YES (20%).", rate=0.2, source=kinds.SOURCE)
    e = evidence.Evidence([article("News")], base, "4 relevant sources", ("NPR",), None, None, None, (), ())
    reply = json.dumps({**json.loads(answer(5)), "adjustment": "It seldom happens."})       # naming no article is fine, as it was given no start
    [(_, _, prompt, r)] = f.run_versions(con, 1, question("Will Acme act?"), (V5,), None, {"wider": e}, lambda *_: None, lambda *_: (reply, 1.0))
    assert "20%" not in prompt and "Starting point:" not in prompt and "Past figures: not available" in prompt
    assert [s.probability for s in r.samples] == [0.05] * 5 and r.probability == wider.settle(0.05, 0.2, 0.5) and 0.05 < r.probability < 0.2
    assert "did not see the starting point, so 5% was moved to 10%" in r.note and saved[0][-1]["base_rate"]["rate"] == 0.2     # kept on record


# --- thinking ---

@pytest.fixture
def model(monkeypatch):
    sent, replies = [], []

    class Reply:
        def __init__(self, message):
            self.message = message

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": self.message}]}
    monkeypatch.setattr(llm.requests, "post", lambda url, timeout, json: sent.append(json) or Reply(replies.pop(0)))
    return sent, replies


@pytest.mark.parametrize("message", [{"content": "", "reasoning_content": "It is unlikely."}, {"content": "<think>It is unlikely.</think>"}, {"content": "<think>It is unlikely."}])
def test_v5_thinks_first_and_the_thinking_is_kept(model, message):
    sent, replies = model
    replies += [message, {"content": answer(12)}]
    text, _ = llm.ask(V5, "the question", 1001)
    first, second = sent
    assert "response_format" not in first and first["max_tokens"] == V5.think_tokens and "/no_think" not in str(first["messages"])
    assert "response_format" in second and "It is unlikely." in second["messages"][2]["content"] and "/no_think" in second["messages"][3]["content"]
    assert json.loads(text)["thinking"] == "It is unlikely." and llm.parse(V5, text)["probability"] == 0.12


@pytest.mark.parametrize("version", [V3, V4])
def test_older_versions_still_send_exactly_one_request_with_two_messages(model, version):
    sent, replies = model
    replies.append({"content": "{}"})
    assert llm.ask(version, "u", 1)[0] == "{}"
    assert len(sent) == 1 and sent[0]["messages"] == [{"role": "system", "content": version.system}, {"role": "user", "content": "u"}]


def test_a_number_made_up_while_thinking_is_still_caught():
    reply = {**llm.parse(V5, answer(12)), "case_yes": "Sales rose 73 percent [1]."}
    assert "73" in checks.problem(reply, V5.system + "prompt 12 1", 1, BaseRate("none"))


def test_v5_is_an_unfinished_experiment_and_not_in_use():
    """PLAN.md, Phase 3c, lists the three conditions for bringing it back. Don't change this test before they are met."""
    from forecaster.versions import ACTIVE
    assert "v5" not in [v.name for v in ACTIVE]


def test_v5_answers_five_times_and_is_told_to_ignore_markets():
    assert V5.runs == 5 and "market" in V5.system
