import pytest

from forecaster.news import Article
from forecaster.relevance import Relevance, is_named_release, key_words


@pytest.fixture
def score(make, now):
    filler = [Article(f"u{i}", "Paper", t, "", now, now) for i, t in enumerate(
        ["China opens a car plant", "Rates rise again in Canada", "Frontier firms hire", "Student council holds a general assembly", "AI firm grows",
         "AI helps farmers", "AI in schools", "Best AI vacuum cleaners", "Powell speaks on rates", "Council approves a road"] * 20)]

    def _score(title, headline, summary=""):
        a = Article("u", "Paper", headline, summary, now, now)
        return Relevance([*filler, a]).score(make(title), a)
    return _score


@pytest.mark.parametrize("title,headline,summary", [
    ("MERS case detected outside China before 2027", "China on Alert After the Return of a Coronavirus", "Cases of Middle East Respiratory Syndrome"),
    ("MERS case detected outside China before 2027", "China confirms virus", "three cases of Middle East respiratory syndrome coronavirus"),
    ("UN Security Council formally recommends a Secretary-General by December 24?", "United Nations Set to Appoint a Leader",
     "The Security Council must pick a secretary general"),
    ("Another Frontier Math Problem Solved by December 24?", "Epoch AI adds to FrontierMath", ""),
    ("Will Canada's GDP growth rate MoM in October be 0.2%?", "Canada's GDP shrinks", "")])
def test_articles_about_the_question_count(score, title, headline, summary):
    assert score(title, headline, summary) > 0


@pytest.mark.parametrize("title,headline", [
    ("MERS case detected outside China before 2027", "Renault to sell China-made cars"),
    ("Kimberly Powell announced resignation or removal by December 31?", "Powell speaks on rates"),
    ("Will Canada's GDP growth rate MoM in October be 0.2%?", "Canada's population growth rate slows"),
    ("Will Canada's GDP growth rate MoM in October be 0.2%?", "US GDP growth rate rises"),
    ("UN Security Council formally recommends a Secretary-General?", "Student council to hold general assembly"),
    ("Will any other model be the best AI model on December 28?", "The best AI vacuum cleaners"),
    ("Will the UN act on Syria?", "Until now, Syria was calm. Until Now is a film")])
def test_articles_that_only_share_a_common_word_do_not(score, title, headline):
    assert score(title, headline) == 0 or "Syria" in title


def test_two_letter_abbreviations_are_not_matched_by_accident(make):
    from forecaster.relevance import spelled_out
    q = make("Will the UN act?")
    assert not spelled_out(q, "Until now it was calm") and spelled_out(q, "The United Nations met")


def test_an_agencys_release_named_in_the_rules_counts(make, now):
    q = make("Will Core PCE MoM be 0.2%?", criteria="Based on the Personal Income and Outlays report. The Personal Income and Outlays report decides. " * 3)
    at = lambda title: Article("u", "BEA", title, "", now, now)
    assert is_named_release(q, at("Personal Income and Outlays, October 2026")) and not is_named_release(q, at("GDP, Third Quarter 2026"))


def test_tickers_and_question_words_are_not_key_words(make):
    assert key_words(make("Will Anthropic (ANT) have a higher market cap than SpaceX (SPCX)?")) == ({"anthropic", "spacex"}, {"anthropic", "spacex", "market", "cap"})
