"""The latest release from the agency that decides a question, including early estimates. All free, no key needed.

Statistics Canada: Open Licence, credit required. Cleveland Fed: noncommercial use with credit.
"""
import html
import json
import re
import time
from datetime import datetime, timezone

from . import config
from .history import MONTHS, month_index, month_name, target_month
from .http import get_text
from .news import Article

STATCAN = "https://www150.statcan.gc.ca"
INDICATORS = f"{STATCAN}/n1/dai-quo/ind1-eng.htm"
NOWCAST = "https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting"
STATCAN_PAUSE = 2                       # their robots.txt asks for 2 seconds between requests
GDP_RELEASES = 25
MONTH = "(" + "|".join(m.title() for m in MONTHS) + ")"
UP, DOWN = r"increased|rose|grew|expanded|edged up|was up|advanced", r"decreased|declined|fell|contracted|edged down|was down"


def strip(fragment):
    fragment = re.sub(r"</?(?:span|abbr|strong|em|b|i|a|sup|sub)\b[^>]*>", "", fragment)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


# --- Statistics Canada: GDP by industry ---

def parse_gdp(page):
    """{month, value, early_month, early, text, previous} from one release page. Raises ValueError if the headline is missing."""
    paragraphs = [strip(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", page, re.S)]
    paragraphs = [p for p in paragraphs if p]
    head = next((i for i, p in enumerate(paragraphs) if re.fullmatch(rf"{MONTH} 20\d\d", p)), None)
    value = re.fullmatch(r"([-−–]?\d+\.\d)%", paragraphs[head + 1]) if head is not None else None
    released = re.search(r"Released:\s*(\d{4}-\d\d-\d\d)", " ".join(paragraphs))
    if not value or not released or "monthly change" not in " ".join(paragraphs[head:head + 4]).lower():
        raise ValueError("no monthly headline figure on the page")
    month, year = paragraphs[head].split()
    this = month_index(int(year), MONTHS.index(month.lower()) + 1)
    out = {"month": this, "value": float(re.sub("[−–]", "-", value[1])), "released": released[1], "early_month": None, "early": None,
           "early_text": None, "text": next((p for p in paragraphs[head + 2:] if len(p) > 60), "")}
    early = next((p for p in paragraphs if re.match(r"Advance (?:information|estimate)", p) and "GDP" in p), None)
    if early:
        first = re.split(r"(?<=[a-z%0-9])\. ", early)[0]
        m = re.search(rf"(?:({UP})|({DOWN}))(?: by)? (\d+\.\d)%", first)
        flat = re.search(r"unchanged|little changed|flat", first)
        if m or flat:
            out |= {"early_month": this + 1, "early": 0.0 if not m else float(m[3]) * (1 if m[1] else -1), "early_text": early}
    link = re.search(r'href="([^"]+)"[^>]*>\s*Previous release', page)
    out["previous"] = link[1] if link else None
    return out


def gdp_releases(log, pause=STATCAN_PAUSE):
    """The latest releases, newest first. Each page is fetched once and kept."""
    path = config.OFFICIAL_CACHE / "statcan_gdp_releases.json"
    known = json.loads(path.read_text("utf-8")) if path.exists() else {}
    index = get_text(INDICATORS).decode("utf-8", "replace")
    link = re.search(r'href="([^"]+)"(?:(?!href=).)*?<h3[^>]*>\s*Gross domestic product by industry\s*</h3>', index, re.S)
    url, out = link[1] if link else None, []
    while url and len(out) < GDP_RELEASES:
        url = STATCAN + "/n1" + url.removeprefix(STATCAN).removeprefix("/n1")
        if url not in known:
            time.sleep(pause)
            try:
                known[url] = parse_gdp(get_text(url).decode("utf-8", "replace"))
            except Exception as e:
                log("Statistics Canada", f"GDP release {url}", repr(e)[:300])
                break
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(known, indent=1), "utf-8")
        out.append({**known[url], "url": url})
        url = known[url]["previous"]
    return out


def early_gdp(log):
    """(newest release, [(month, early estimate, first official figure)])"""
    releases = gdp_releases(log)
    first = {r["month"]: r["value"] for r in releases}
    return releases[0], [(r["early_month"], r["early"], first[r["early_month"]]) for r in releases
                         if r["early_month"] in first and r["early"] is not None]


def latest_gdp_article(q, now, log):
    r = gdp_releases(log)[0]
    text = " ".join(filter(None, (r["early_text"], r["text"])))
    return Article(r["url"], "Statistics Canada", f"Gross domestic product by industry, {month_name(r['month'])}", text,
                   datetime.fromisoformat(r["released"]).replace(tzinfo=timezone.utc), now)


# --- Cleveland Fed: early estimates of US inflation ---

NOWCAST_NAMES = (("core pce", "Core PCE"), ("core cpi", "Core CPI"), ("pce", "PCE"), ("cpi", "CPI"), ("inflation", "CPI"))


def parse_nowcast(page):
    """{("month" or "year", month number, measure): (percent, updated)}. Blank cells mean the real figure is already out."""
    out = {}
    for change, kind in (("month-over-month", "month"), ("year-over-year", "year")):
        table = re.search(rf"<caption>Inflation, {change} percent change</caption>(.*?)</table>", page, re.S)
        rows = [[strip(c) for c in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", row, re.S)]
                for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[1] if table else "", re.S)]
        for row in rows[1:]:
            m = re.fullmatch(rf"{MONTH} (20\d\d)", row[0])
            if m and len(row) == len(rows[0]):
                month = month_index(int(m[2]), MONTHS.index(m[1].lower()) + 1)
                out |= {(kind, month, name): (float(v), row[-1]) for name, v in zip(rows[0][1:-1], row[1:-1]) if v}
    return out


def nowcast_article(q, now, log):
    title, month = q.title.lower(), target_month(q)
    name = next((n for key, n in NOWCAST_NAMES if key in title), None)
    kind = "year" if re.search(r"yoy|annual|year", title) else "month"
    found = parse_nowcast(get_text(NOWCAST).decode("utf-8", "replace")).get((kind, month, name)) if name and month else None
    if not found:
        return None
    return Article(NOWCAST, "Cleveland Fed", f"Inflation nowcast for {month_name(month)}",
                   f"An early estimate, not the official figure: {name} inflation for {month_name(month)} is estimated at {found[0]:.2f}% "
                   f"{'from a year earlier' if kind == 'year' else 'from the month before'} (updated {found[1]}).", now, now)


FINDERS = (("statistics canada", r"gdp.*\bmom\b|monthly gdp|gdp.*month", latest_gdp_article),
           ("bureau of economic analysis", r"\bpce\b", nowcast_article),
           ("bureau of labor statistics", r"\bcpi\b|inflation", nowcast_article))


def articles(q, now, log):
    """Releases that matter whatever the news says. An unreachable agency is logged and skipped."""
    out = []
    for agency, about, find in FINDERS:
        if agency in q.criteria.lower() and re.search(about, q.title.lower()):
            try:
                a = find(q, now, log)
            except Exception as e:
                log(agency.title(), f"latest release: {q.title}", repr(e)[:300])
                continue
            if a:
                out.append(a)
    return out
