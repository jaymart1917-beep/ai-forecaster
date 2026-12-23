from datetime import timedelta

import pytest

from forecaster.filters import DAY_BEGUN, day_has_begun, reject_reason


@pytest.mark.parametrize("title,reason", [
    ("Will the Lakers win the NBA title?", "sports"),
    ("Daily Coinflip", "game or poll"),
    ("Will Santa deliver 8 billion gifts for Christmas 2026?", "joke question"),
    ("Did a famous politician have sex with a rival?", "crude or about someone's private life"),
    ("Will I finish my thesis?", "personal or about the platform"),
    ("Will Bitcoin hit $150,000?", "price-level bet"),
    ("Will there be a major cyberattack?", "vague wording"),
    ("Will the US enter a recession by the end of 2025?", "asks about a past period"),
    ("Will AI pass the test by 2030?", "outcome is beyond the closing date"),
    ("Will a famous person die in 2026?", "about a person's death or arrest"),
    ("Will the CEO be arrested by December 31, 2026?", "about a person's death or arrest"),
])
def test_bad_titles_are_rejected_with_a_reason(make, now, title, reason):
    assert reject_reason(make(title), now) == reason


@pytest.mark.parametrize("title", [
    "Will Santa Clara County pass the housing bill?", "Will Core PCE MoM be 0.2% in November?", "Will China invade Taiwan by end of 2026?",
    "Will the US invade Iran before 2027?", "Will Mexico's unemployment rate be 2.8% or less?"])
def test_good_questions_pass(make, now, title):
    assert reject_reason(make(title), now) is None


def test_time_window(make, now):
    assert reject_reason(make("Fed cuts?", days=0.5), now) == "closes too soon"
    assert reject_reason(make("Fed cuts?", days=15), now) == "closes after 14 days"
    assert reject_reason(make("Fed cuts?", days=14), now) is None


def test_thin_or_opinion_based_rules(make, now):
    assert reject_reason(make("Fed cuts?", criteria="Yes if so."), now) == "resolution rules too thin"
    assert reject_reason(make("Fed cuts?", criteria="Rules. " * 30 + "Resolves at my discretion."), now) \
        == "resolved by opinion"


@pytest.mark.parametrize("title,hour,begun", [      # the clock starts at 12:00 UTC on 21 Dec, when it is already 22 Dec at UTC+14
    ("Will Ukraine target Moscow on December 22, 2026?", 0, True),
    ("Will Ukraine target Moscow on December 23, 2026?", 0, False),
    ("Will Ukraine target Moscow on December 23, 2026?", 21, False),
    ("Will Ukraine target Moscow on December 23, 2026?", 22, True),
    ("Will ships pass on Dec 22?", 0, True),
    ("Will missiles land on 22 December, 2026?", 0, True),
    ("Will missiles land on the 22nd of December?", 0, True),
    ("Will he be leader on 1 January 2027?", 0, False),
    ("Will he be leader on January 1?", 0, False),
    ("Will it happen by December 22, 2026?", 0, False),
    ("Will the ceasefire hold through December 22?", 0, False),
    ("Will the rate rise in December?", 0, False),
    ("Will it happen on February 30?", 0, False)])
def test_one_day_questions_are_skipped_once_the_day_has_begun_anywhere(make, now, title, hour, begun):
    at = now + timedelta(hours=hour)
    q = make(title, days=5)
    assert day_has_begun(q, at) is begun
    assert (reject_reason(q, at) == DAY_BEGUN) is begun
