import json
from dataclasses import fields

from forecaster import collect as c
from forecaster import db
from forecaster.config import SOURCES
from forecaster.models import Question
from forecaster.sources import FETCHERS, manifold, polymarket

MARKET = {"id": "1", "question": "Will it happen?", "outcomes": '["Yes", "No"]', "outcomePrices": '["0.7313", "0.2687"]',
          "lastTradePrice": 0.7313, "description": "Rules", "endDate": "2026-12-25T00:00:00Z", "volumeNum": 5,
          "tags": [{"slug": "economy"}], "events": [{"id": "9", "slug": "it"}]}


def test_choose_balances_categories_and_removes_duplicates(make, now):
    pool = [make("Will Iran sign a deal?", category="world", days=2), make("Iran signs deal?", source="manifold", days=9),
            make("Core PCE at 0.2%?", category="economics", days=5), make("Mars probe launches?", category="science", days=12)]
    chosen, skipped = c.choose(pool, 10, now)
    assert sorted(q.category for q in chosen) == ["economics", "science", "world"]
    assert [why for _, why in skipped] == ["near-duplicate of: Will Iran sign a deal?"]


def test_closing_dates_are_spread_when_alternatives_exist(make, now):
    names = ("Peru", "Chile", "Ghana", "Kenya")
    pool = [make(f"Will {n} sign?", days=10, activity=9) for n in names] + [make("Mars launch?", days=3), make("Tariff vote?", days=6)]
    assert sum(q.closes_at == pool[0].closes_at for q in c.choose(pool, 4, now)[0]) == 2


def test_choose_skips_questions_already_saved(make, now):
    old = make("Will Iran sign a deal?")
    chosen, skipped = c.choose([make("Iran signs deal?", source="manifold")], 5, now, existing=[old])
    assert not chosen and "near-duplicate" in skipped[0][1]


def test_one_story_cannot_dominate(make, now):
    pool = [make(t) for t in ("Will Iran hold elections?", "Will Iran leave OPEC?", "Will Iran reopen airports?")]
    assert len(c.choose(pool, 3, now)[0]) == 2


def test_choice_does_not_depend_on_input_order(make, now):
    pool = [make(f"Will {n} sign the treaty text?", activity=i % 3) for i, n in enumerate(["Peru", "Chile", "Ghana"])]
    assert c.choose(pool, 2, now)[0] == c.choose(pool[::-1], 2, now)[0]


def test_market_price_is_never_kept():
    q, _ = polymarket.parse_market(MARKET)
    assert "0.7313" not in repr(q)
    m = {"id": "a", "question": "Will it happen?", "probability": 0.7313, "url": "u", "createdTime": 1, "closeTime": 2,
         "groupSlugs": ["economics"], "textDescription": "Rules", "uniqueBettorCount": 20}
    q2, _ = manifold.parse_market(m)
    assert "0.7313" not in repr(q2)
    assert not any("prob" in f.name or "price" in f.name for f in fields(Question))


def test_non_binary_and_sports_markets_are_dropped():
    assert polymarket.parse_market({**MARKET, "outcomes": json.dumps(["A", "B"])})[1] == "not a yes/no question"
    assert "sports" in polymarket.parse_market({**MARKET, "tags": [{"slug": "economy"}, {"slug": "sports"}]})[1]


def test_short_group_names_match_whole_words_only():
    assert manifold.categorise(["taiwan"]) is None
    assert manifold.categorise(["ai-safety"]) == "tech"


def test_kalshi_is_not_a_source():
    assert set(FETCHERS) == set(SOURCES) == {"polymarket", "manifold"}


def test_failures_and_rejections_are_recorded(monkeypatch, make, now):
    def broken(_now, _log):
        raise RuntimeError("site down")

    good, bad = make("Will Peru sign the treaty?"), make("Daily Coinflip")
    monkeypatch.setattr(db, "utcnow", lambda: now)
    monkeypatch.setattr(c, "FETCHERS", {"polymarket": lambda _n, _l: ([good, bad], []), "manifold": broken})
    con = db.connect(":memory:")
    _, chosen, *_ = c.collect(con, 5)
    assert chosen == [good] == db.load_questions(con)
    assert con.execute("SELECT reason FROM rejections").fetchone()[0] == "game or poll"
    assert "site down" in con.execute("SELECT error FROM failures").fetchone()[0]
    assert con.execute("SELECT finished_at FROM runs").fetchone()[0]
