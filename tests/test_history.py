from datetime import date, datetime, timedelta, timezone

import pytest

from forecaster import history as h
from forecaster.history import NONE_FOUND, Series, month_index as mi


@pytest.mark.parametrize("title,limits", [
    ("Will Core PCE MoM be 0.2% in November?", (2, 2)), ("Will PCE MoM be 0.6% or more in November?", (6, None)),
    ("Will PCE MoM be 0.0% or less in November?", (None, 0)), ("Will X be between 2.9% and 3.0%?", (29, 30)),
    ("Will X be less than or equal to 2.8%?", (None, 28)), ("Will X be ≥2.6%?", (26, None)), ("Will X be at least 0.8%?", (8, None)),
    ("Will X be less than 0.0%?", (None, -1)), ("Will X be -0.1% in May?", (-1, -1)), ("Will Peru sign the treaty?", None)])
def test_question_wording_becomes_the_right_range(title, limits):
    assert h.value_range(title) == limits


def test_month_is_taken_from_the_title_and_never_from_the_future(make):
    assert h.target_month(make("Will PCE be 0.2% in November?")) == mi(2026, 11)
    assert h.target_month(make("Will CPI be 0.2% in December?", closes_at=datetime(2027, 1, 13, tzinfo=timezone.utc))) == mi(2026, 12)
    assert h.target_month(make("Will GDP grow 0.2% in October 2026?")) == mi(2026, 10)
    assert h.target_month(make("Will GDP grow?")) is None


def flow(values, last=mi(2026, 10), kind="flow", **more):
    return Series("thing", "Agency", "u", {last - len(values) + 1 + i: v for i, v in enumerate(values)}, kind, **more)


def test_flow_base_rate_is_a_plain_count(make, now):
    b = h.monthly(make("Will thing be 0.2% in November?"), flow([0.2, 0.3, 0.1] * 12), now)
    assert (b.hits, b.cases, b.rate) == (12, 36, pytest.approx(1 / 3)) and "12 of 36 times (33%)" in b.text and b.decided is None


def test_level_base_rate_applies_past_changes_to_the_latest_value(make, now):
    values = [3.0, 3.1, 3.0, 3.0] * 6                               # ends on 3.0; changes are +0.1, -0.1, 0, 0 ...
    b = h.monthly(make("Will thing be 3.0% in November?"), flow(values, kind="level"), now)
    changes = [round(y - x, 1) for x, y in zip(values, values[1:])]
    assert (b.hits, b.cases) == (changes.count(0.0), 23) and "latest value (3.0% in Oct 2026)" in b.text


def test_unadjusted_figures_are_compared_with_the_same_month_only(make, now):
    points = {mi(y, m): 3.0 + (0.5 if m == 11 else 0) for y in range(2005, 2027) for m in range(1, 13) if (y, m) <= (2026, 10)}
    b = h.monthly(make("Will thing be 3.5% in November?"), Series("thing", "Agency", "u", points, "level", seasonal=True), now)
    assert (b.hits, b.cases) == (21, 21)


def test_already_published_figure_means_the_question_is_settled(make, now):
    b = h.monthly(make("Will thing be 0.2% in November?"), flow([0.2] * 20, last=mi(2026, 11)), now)
    assert "already published Nov 2026: 0.2%, which means YES" in b.decided and b.rate is None


def test_too_few_or_too_old_values_give_no_base_rate(make, now):
    q = make("Will thing be 0.2% in November?")
    assert h.monthly(q, flow([0.2] * 9), now) is None and h.monthly(q, flow([0.2] * 30, last=mi(2026, 7)), now) is None


def rules(word):
    return f"Resolves YES if the Daily Treasury Par Yield is {word} than the listed value on any date. " * 3


def yields(values, end=date(2026, 12, 18)):
    days, d = [], end
    while len(days) < len(values):
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return list(zip(reversed(days), values))


def test_touch_base_rate_counts_past_moves_of_the_needed_size(make, now):
    q = make("Will the 10-year Treasury yield hit 5.5% before 2027?", criteria=rules("higher"),
             closes_at=datetime(2027, 1, 1, 4, 59, tzinfo=timezone.utc), opened=5)
    flat = h.touches(q, yields([5.0] * 300), now, "Fed", "u")
    assert (flat.hits, flat.cases) == (0, 292) and "rise by 0.50 points within 8 working days" in flat.text
    jumpy = h.touches(q, yields([5.0, 5.6] * 150 + [5.0]), now, "Fed", "u")
    assert jumpy is not None and jumpy.decided          # it touched 5.6 after the question opened
    before = h.touches(make(q.title, criteria=q.criteria, closes_at=q.closes_at, opened=2), yields([5.6] * 280 + [5.0] * 20), now, "Fed", "u")
    assert before.decided is None                       # it was above, but only before the question opened


def test_touch_reads_the_direction_from_the_rules(make, now):
    q = make("Will the 10-year Treasury yield dip below 4.8% before 2027?", criteria=rules("lower"), opened=5)
    b = h.touches(q, yields([5.0] * 300), now, "Fed", "u")
    assert "fall by 0.21 points" in b.text              # exactly 4.80 is not below 4.80
    assert h.touches(make(q.title, criteria="No direction given here. " * 9), yields([5.0] * 300), now, "Fed", "u") is None


def test_rare_event_base_rate_and_already_happened(make, now):
    q = make("US bank failure by December 31, 2026?", closes_at=datetime(2027, 1, 1, 4, 59, tzinfo=timezone.utc), opened=10)
    old = [date(2026, 11, 27), date(2025, 6, 1)]
    b = h.at_least_one(q, old, date(2026, 12, 20), now, "FDIC", "u", "a US bank failure")
    assert (b.hits, b.cases) == (22, 365 * 5 - 11) and "2 cases" in b.text
    assert h.at_least_one(q, [date(2026, 12, 15), *old], date(2026, 12, 20), now, "FDIC", "u", "a US bank failure").decided


def test_hottest_rank(make, now):
    table = {mi(y, m): (y - 1990) / 100 for y in range(1980, 2027) for m in range(1, 13) if (y, m) <= (2026, 11)}
    q = lambda place: make(f"Will December 2026 be the {place} hottest on record?")
    assert h.hottest_rank(q("1st"), table, now, "NASA", "u").rate == 1.0
    assert h.hottest_rank(q("2nd"), table, now, "NASA", "u").rate == 0.0
    assert h.hottest_rank(q("1st"), {**table, mi(2026, 12): 0.1}, now, "NASA", "u").decided


NEW = ("From the preceding month, the <b>PCE price index</b> for June decreased 0.1 percent . Excluding food and energy, the PCE price index "
       "increased 0.1 percent. From the same month one year ago, the PCE price index for June increased 3.7 percent . Excluding food and "
       "energy, the PCE price index increased 3.3 percent from one year ago.")
OLD = ("The PCE price index decreased less than 0.1 percent. Excluding food and energy, the PCE price index increased 0.1 percent (table 5). "
       "From the same month one year ago, the PCE price index for May increased 2.6 percent. Prices for goods decreased 0.1 percent and prices "
       "for services increased 3.9 percent. Excluding food and energy, the PCE price index increased 2.6 percent from one year ago.")


def test_bea_release_wording_old_and_new():
    assert h.parse_bea(NEW) == {"pce_mom": -0.1, "core_mom": 0.1, "pce_yoy": 3.7, "core_yoy": 3.3}
    assert h.parse_bea(OLD) == {"pce_mom": 0.0, "core_mom": 0.1, "pce_yoy": 2.6, "core_yoy": 2.6}
    assert h.parse_bea("This page is about something else.") == {}


def test_bea_releases_are_kept_and_not_downloaded_again(monkeypatch, now):
    asked = []
    monkeypatch.setattr(h, "get_text", lambda url: asked.append(url) or NEW.encode())
    first = h.bea(now, print)
    count = len(asked)
    assert first == h.bea(now, print) and count == 38 and len(asked) == count
    assert asked[0].endswith("/news/2026/personal-income-and-outlays-november-2026") and any("/2026/personal-income-and-outlays-december-2025" in u for u in asked)


def test_no_match_or_broken_source_says_none_found_and_never_guesses(make, now, monkeypatch):
    log = []
    assert h.base_rate(make("Will Peru sign the treaty?"), now, print).text == NONE_FOUND == "No base rate found."

    def down(*_a, **_k):
        raise RuntimeError("site down")
    monkeypatch.setattr(h, "get_json", down)
    b = h.base_rate(make("US bank failure by December 31, 2026?", criteria="According to the FDIC list. " * 9), now, lambda *r: log.append(r))
    assert b.text == NONE_FOUND and b.rate is None and "site down" in log[0][2]
