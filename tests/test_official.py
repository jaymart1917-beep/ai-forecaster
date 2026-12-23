import json

import pytest

from forecaster import config, history as h, official as o
from forecaster.history import BaseRate, month_index as mi


def page(month="September 2026", value="-0.3", early="real GDP increased 0.2% in October. More.", previous="/daily-quotidien/261030/dq261030a-eng.htm"):
    return (f'<a href="{previous}">Previous release</a><p>Released: 2026-11-30</p><p><b>{month}</b></p><p>{value[0]}<span>{value[1:]}%</span></p>'
            f"<p>(monthly change)</p><p>Real gross domestic product (GDP) was down in September, the largest fall in four years.</p>"
            f"<p>Advance information indicates that {early}</p>")


def test_release_page_gives_headline_and_early_estimate():
    r = o.parse_gdp(page())
    assert (r["month"], r["value"], r["early_month"], r["early"], r["released"]) == (mi(2026, 9), -0.3, mi(2026, 10), 0.2, "2026-11-30")
    assert o.parse_gdp(page(early="real GDP decreased 0.1% in October."))["early"] == -0.1
    assert o.parse_gdp(page(early="real GDP by industry was essentially unchanged in October."))["early"] == 0.0
    assert o.parse_gdp(page(early="something else about GDP."))["early"] is None
    with pytest.raises(ValueError):
        o.parse_gdp("<p>Released: 2026-11-30</p><p>Another topic</p>")


def test_releases_are_followed_back_and_each_page_is_fetched_once(monkeypatch):
    index = '<a href="/x"><h3>Farm income</h3></a><a href="/daily-quotidien/261130/b.htm"><p></p><h3 class="k">Gross domestic product by industry</h3></a>'
    pages = {"b.htm": page(previous="/daily-quotidien/261030/a.htm"), "a.htm": page("August 2026", "+0.0", previous="/daily-quotidien/none.htm")}
    asked = []

    def get(url):
        asked.append(url)
        return (index if url == o.INDICATORS else pages[url.rsplit("/", 1)[-1]]).encode()
    monkeypatch.setattr(o, "get_text", get)
    log = []
    pages["a.htm"] = pages["a.htm"].replace("+<span>0.0%", "<span>0.0%")
    first = o.gdp_releases(lambda *r: log.append(r), pause=0)
    assert [r["value"] for r in first] == [-0.3, 0.0] and log           # the missing third page is logged, not hidden
    count = len(asked)
    o.gdp_releases(lambda *r: None, pause=0)
    assert len(asked) == count + 2                                       # the index and the page that failed
    assert len(json.loads((config.OFFICIAL_CACHE / "statcan_gdp_releases.json").read_text("utf-8"))) == 2


def test_base_rate_uses_how_far_past_early_estimates_were_off(make):
    q = make("Will Canada's GDP growth rate MoM in October 2026 be between 0.2% and 0.3%?")
    newest = {"early_month": mi(2026, 10), "early": 0.2, "released": "2026-11-30"}
    plain = BaseRate("Plain count.", rate=0.22, hits=8, cases=36, source="Statistics Canada")
    past = [(i, 0.1, 0.1 + m) for i, m in enumerate([0.0, 0.1, -0.1, -0.2] * 4)]
    b = h.after_early_estimate(q, newest, past, plain)
    assert (b.hits, b.cases, b.rate) == (8, 16, 0.5) and "early estimate for Oct 2026 is 0.2%" in b.text and "Plain count." in b.text
    assert h.after_early_estimate(q, {**newest, "early_month": mi(2026, 9)}, past, plain) is plain
    assert h.after_early_estimate(q, newest, past[:5], plain) is plain


NOW_PAGE = ("<caption>Inflation, month-over-month percent change</caption><tr><th>Month</th><th>CPI</th><th>Core PCE</th><th>Updated</th></tr>"
            "<tr><td>December 2026</td><td>0.05</td><td>0.28</td><td>12/21</td></tr><tr><td>November 2026</td><td></td><td>0.25</td><td>12/21</td></tr></table>")


def test_cleveland_fed_estimate_is_labelled_as_an_estimate(make, now, monkeypatch):
    monkeypatch.setattr(o, "get_text", lambda _: NOW_PAGE.encode())
    rules = "According to the Bureau of Economic Analysis. " * 6
    a, = o.articles(make("Will Core PCE MoM be 0.2% in November?", criteria=rules), now, print)
    assert "not the official figure" in a.summary and "0.25%" in a.summary and a.source == "Cleveland Fed"
    assert o.parse_nowcast(NOW_PAGE).get(("month", mi(2026, 11), "CPI")) is None     # blank: the real figure is out


def test_unreachable_agency_is_logged_and_skipped(make, now, monkeypatch):
    def down(_):
        raise RuntimeError("site down")
    monkeypatch.setattr(o, "get_text", down)
    log = []
    assert o.articles(make("Will Core PCE MoM be 0.2% in November?", criteria="Bureau of Economic Analysis. " * 9), now, lambda *r: log.append(r)) == []
    assert "site down" in log[0][2]
