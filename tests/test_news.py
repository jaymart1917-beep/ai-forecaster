from dataclasses import replace
from datetime import timedelta

import pytest

from forecaster import news
from forecaster.news import Article, parse_feed, pick, screen

RSS = b"""<rss><channel><item><title>Peru &amp; Chile sign</title><link>https://x.test/1</link>
<description>&lt;p&gt;A &lt;b&gt;deal&lt;/b&gt;&lt;/p&gt;</description><pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>No date</title><link>https://x.test/2</link></item></channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom item</title><link href="https://x.test/3"/>
<published>2026-12-20T10:00:00Z</published><summary>Text</summary></entry></feed>"""


def art(now, title, days=1, source="BBC World", summary="", url=None):
    return Article(url or f"https://x.test/{title}", source, title, summary, now - timedelta(days=days), now)


def test_rss_and_atom_keep_link_date_and_retrieval_time(now):
    [a] = parse_feed("BBC World", RSS, now)
    assert (a.url, a.title, a.summary, a.retrieved_at) == ("https://x.test/1", "Peru & Chile sign", "A deal", now)
    assert a.published_at.day == 21
    assert parse_feed("BBC World", ATOM, now)[0].url == "https://x.test/3"


def test_feed_with_entities_is_refused(now):
    with pytest.raises(ValueError):
        parse_feed("x", b'<!DOCTYPE a [<!ENTITY b "c">]><a/>', now)


def test_old_and_future_articles_are_dropped_but_official_history_is_kept(now):
    arts = [art(now, "old", 40), art(now, "future", -2), art(now, "bea", 40, "BEA"), art(now, "new", 2)]
    assert [a.title for a in screen(arts, now)[0]] == ["bea", "new"]


def test_blocked_articles_come_back_with_a_reason(now):
    good, bad = screen([art(now, "Peru deal", summary="Polymarket says 80%")], now)
    assert not good and bad[0][1] == "quotes market or betting odds"


def test_pick_needs_the_named_subject_and_skips_repeats(make, now):
    pool = [art(now, "Peru signs treaty"), art(now, "Peru signs the treaty", source="NPR News"),
            art(now, "Ghana signs treaty"), art(now, "Weather today")]
    assert len(pick(make("Will Peru sign the treaty?"), pool)) == 1


def test_rules_text_helps_find_official_releases(make, now):
    q = make("Will Core PCE be 0.2%?", criteria="Uses the BEA Personal Income and Outlays report. " * 4)
    a = art(now, "Personal Income and Outlays, October", summary="From the BEA. The PCE index rose.", source="BEA")
    assert pick(q, [a, art(now, "Personal finance tips")]) == [a]


def test_gdelt_stops_after_two_refusals_and_logs_them(monkeypatch, make):
    calls, log = [], []
    monkeypatch.setattr(news, "GDELT_PAUSE", 0)
    monkeypatch.setattr(news, "get_json", lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(RuntimeError("429")))
    g = news.Gdelt(lambda *r: log.append(r))
    assert [g.search(make("Will Peru sign?")) for _ in range(4)] == [[]] * 4
    assert len(calls) == len(log) == 2


def test_official_release_text_replaces_summary_but_news_sites_are_never_scraped(monkeypatch, make, now):
    page = ("<p>Excluding food and energy, the PCE price index increased 0.3 percent in the month.</p>"
            "<p>Polymarket says there is a 90% chance that the PCE price index excluding food rises.</p>"
            + "<p>Unrelated staffing notice about office opening hours and parking. " + "z" * 1750 + "</p>").encode()
    asked = []
    monkeypatch.setattr(news, "get_text", lambda url: asked.append(url) or page)
    q = make("Will Core PCE be 0.2%?", criteria="The PCE price index excluding food and energy. " * 4)
    bea, bbc = art(now, "Release", source="BEA", summary="short"), art(now, "Story", summary="feed text")
    a, b = news.add_full_text(q, [bea, bbc], lambda *_: None)
    assert a.summary == "Excluding food and energy, the PCE price index increased 0.3 percent in the month."
    assert b == bbc and asked == [bea.url]


def test_full_text_failure_keeps_the_summary_and_is_logged(monkeypatch, make, now):
    monkeypatch.setattr(news, "get_text", lambda url: (_ for _ in ()).throw(RuntimeError("down")))
    log, bea = [], art(now, "Release", source="BEA", summary="short")
    assert news.add_full_text(make("PCE?"), [bea], lambda *r: log.append(r)) == [bea] and log[0][0] == "BEA"
