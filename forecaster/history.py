"""Real past values from official sources, with base rates counted in Python. The model never supplies these numbers.

FRED is not used: its terms ban storing the data and using it with AI. These sources allow it and need no key.
If a question does not match a known series, or the data cannot be fetched, the answer is "No base rate found."
"""
import csv
import io
import json
import re
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta

from . import config, db
from .http import get_json, get_text, post_json

NONE_FOUND = "No base rate found."
MONTHS = ("january february march april may june july august september october november december").split()
MIN_CASES = 10                  # fewer past cases than this is not a base rate
MONTHLY_CASES = 36
YIELD_YEARS, FAILURE_YEARS, CLIMATE_YEARS = 20, 5, 30


@dataclass(frozen=True)
class BaseRate:
    text: str                   # shown to the model and to the user
    rate: float | None = None
    hits: int = 0
    cases: int = 0
    source: str = ""
    url: str = ""
    recent: tuple = ()          # latest (period, value) pairs
    decided: str | None = None  # set when the official figure is already out, so there is nothing left to forecast
    retrieved_at: str = ""

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class Series:
    name: str
    source: str
    url: str
    points: dict                # {months since year 0: value}
    kind: str                   # "flow": compare past values. "level": compare past changes from the latest value.
    seasonal: bool = False      # not seasonally adjusted, so only compare with the same month of earlier years
    note: str = ""


# --- Reading the question ---

NUMBER = r"(-?\d+(?:\.\d+)?)\s*%?"


def value_range(title):
    """The YES range in tenths, as (low, high) with None for no limit, or None if the wording is not understood."""
    t = title.lower().replace("−", "-")
    n = lambda x: round(float(x) * 10)
    for pattern, make in (
            (rf"between {NUMBER} and {NUMBER}", lambda a, b: (n(a), n(b))),
            (rf"(?:less than or equal to|at most|≤)\s*{NUMBER}", lambda a: (None, n(a))),
            (rf"(?:greater than or equal to|at least|≥)\s*{NUMBER}", lambda a: (n(a), None)),
            (rf"{NUMBER} or (?:less|lower|below)", lambda a: (None, n(a))),
            (rf"{NUMBER} or (?:more|higher|above|greater)", lambda a: (n(a), None)),
            (rf"(?:less than|below|under)\s*{NUMBER}", lambda a: (None, n(a) - 1)),
            (rf"(?:more than|greater than|above|over)\s*{NUMBER}", lambda a: (n(a) + 1, None)),
            (rf"\bbe {NUMBER}(?=\s|\?|$)", lambda a: (n(a), n(a)))):
        found = re.search(pattern, t)
        if found:
            return make(*found.groups())
    return None


def fits(value, limits):
    low, high = limits
    v = round(value * 10)
    return (low is None or v >= low) and (high is None or v <= high)


def month_index(year, month):
    return year * 12 + month - 1


def month_name(i):
    return f"{MONTHS[i % 12][:3].title()} {i // 12}"


def target_month(q):
    """The month the figure is for: the one named in the title, in the given year or the latest one before closing."""
    found = re.search(rf"\b({'|'.join(MONTHS)})\b(?:\s+(\d{{4}}))?", q.title.lower())
    if not found:
        return None
    month, year = MONTHS.index(found[1]) + 1, q.closes_at.year
    if found[2]:
        return month_index(int(found[2]), month)
    i = month_index(year, month)
    return i if i < month_index(q.closes_at.year, q.closes_at.month) + 1 else i - 12


# --- Counting ---

def monthly(q, s, now):
    limits, target = value_range(q.title), target_month(q)
    if limits is None or target is None or not s.points:
        return None
    base = dict(source=s.source, url=s.url, retrieved_at=now.isoformat(),
                recent=tuple((month_name(i), round(v, 2)) for i, v in sorted(s.points.items())[-6:]))
    if target in s.points:
        value = s.points[target]
        answer = "YES" if fits(value, limits) else "NO"
        said = f"{s.source} has already published {month_name(target)}: {value:.1f}%, which means {answer}."
        return BaseRate(text=said, decided=said, **base)
    last = max(s.points)
    gap = target - last
    if not 1 <= gap <= 3:
        return None                 # too stale to say anything about the target month
    latest = s.points[last]
    if s.kind == "flow":
        cases = [v for i, v in sorted(s.points.items())][-MONTHLY_CASES:]
        what = f"In the last {len(cases)} published months, {s.name} was in the YES range"
    else:
        moves = [(i, s.points[i] - s.points[i - gap]) for i in sorted(s.points) if i - gap in s.points]
        if s.seasonal:
            moves = [(i, m) for i, m in moves if i % 12 == target % 12]
            period = f"the {MONTHS[last % 12][:3].title()} to {MONTHS[target % 12][:3].title()} change in {len(moves)} earlier years"
        else:
            moves = moves[-60:]
            period = f"each of the last {len(moves)} changes over {gap} month{'s' * (gap > 1)}"
        cases = [latest + m for _, m in moves]
        what = (f"Applying {period} to the latest value ({latest:.1f}% in {month_name(last)}) puts {s.name} in the YES range")
    if len(cases) < MIN_CASES:
        return None
    hits = sum(fits(v, limits) for v in cases)
    text = (f"{what} {hits} of {len(cases)} times ({hits / len(cases):.0%}). Latest values: "
            + ", ".join(f"{m} {v:.1f}%" for m, v in base["recent"]) + f". Source: {s.source}.{s.note}")
    return BaseRate(text=text, rate=hits / len(cases), hits=hits, cases=len(cases), **base)


def workdays(start, end):
    days = (start + timedelta(days=i) for i in range(1, (end - start).days + 1))
    return sum(d.weekday() < 5 and (d.month, d.day) not in ((12, 25), (1, 1)) for d in days)


def touches(q, daily, now, source, url):
    """Will a daily value reach a level before the deadline? daily = [(date, value)], oldest first."""
    found = re.search(NUMBER + r"(?=[^\d]|$)", re.sub(r"\b\d+-year\b", "", q.title.lower()))
    rules = q.criteria.lower()
    down, up = "lower than the listed" in rules, "higher than the listed" in rules
    if not found or down == up or not daily:
        return None
    level, last_day, last = float(found[1]), daily[-1][0], daily[-1][1]
    reached = (lambda v: v < level) if down else (lambda v: v >= level)
    base = dict(source=source, url=url, retrieved_at=now.isoformat(),
                recent=tuple((d.isoformat(), v) for d, v in daily[-6:]))
    opened = q.opened_at.date() if q.opened_at else last_day
    hit = next(((d, v) for d, v in daily if d >= opened and reached(v)), None)
    if hit:
        said = f"{source} shows it already happened: {hit[1]:.2f}% on {hit[0]:%d %b %Y}, after the question opened."
        return BaseRate(text=said, decided=said, **base)
    days = workdays(last_day, (q.closes_at - timedelta(hours=5)).date())
    values = [v for d, v in daily if d.year >= last_day.year - YIELD_YEARS]
    need = abs(level - last) + (0.005 if down else 0)
    if days < 1 or len(values) < 250:
        return None
    moves = [(last_ - min(w) if down else max(w) - last_)
             for last_, w in ((values[i], values[i + 1:i + 1 + days]) for i in range(len(values) - days))]
    hits = sum(m >= need - 1e-9 for m in moves)
    side = "fall" if down else "rise"
    text = (f"The latest value is {last:.2f}% on {last_day:%d %b %Y}, so it must {side} by {need:.2f} points within {days} working "
            f"days. Since {last_day.year - YIELD_YEARS}, a {side} that big happened within {days} working days from "
            f"{hits} of {len(moves)} starting days ({hits / len(moves):.1%}; the periods overlap). Source: {source}.")
    return BaseRate(text=text, rate=hits / len(moves), hits=hits, cases=len(moves), **base)


def at_least_one(q, dates, as_of, now, source, url, what):
    """Will an event of a kind that is officially listed happen again before the deadline?"""
    opened = q.opened_at.date() if q.opened_at else as_of
    since = [d for d in dates if d >= opened]
    base = dict(source=source, url=url, retrieved_at=now.isoformat(),
                recent=tuple((d.isoformat(), 1) for d in sorted(dates)[-6:]))
    if since:
        said = f"{source} already lists {what} on {since[0]:%d %b %Y}, after the question opened."
        return BaseRate(text=said, decided=said, **base)
    days, start = (q.closes_at.date() - now.date()).days, as_of - timedelta(days=365 * FAILURE_YEARS)
    if days < 1:
        return None
    have = set(dates)
    starts = [start + timedelta(days=i) for i in range((as_of - start).days - days)]
    hits = sum(any(s + timedelta(days=k) in have for k in range(1, days + 1)) for s in starts)
    count = sum(d >= start for d in dates)
    text = (f"There were {count} cases of {what} in the last {FAILURE_YEARS} years, the latest on {max(dates):%d %b %Y}. A {days}-day "
            f"period contained at least one {hits / len(starts):.0%} of the time ({hits} of {len(starts)} starting days, overlapping). "
            f"Source: {source}, list updated {as_of:%d %b %Y}.")
    return BaseRate(text=text, rate=hits / len(starts), hits=hits, cases=len(starts), **base)


def hottest_rank(q, table, now, source, url):
    """table = {months since year 0: temperature}. Where would the month rank among the same months of other years?"""
    found = re.search(r"\b(\d+)(?:st|nd|rd|th)[- ](?:hottest|warmest)( on record)?( or lower)?", q.title.lower())
    target = target_month(q)
    if not found or target is None or not table:
        return None
    wanted, or_lower = int(found[1]), bool(found[3])
    earlier = [v for i, v in table.items() if i % 12 == target % 12 and i < target]
    rank = lambda v: 1 + sum(e > v + 1e-9 for e in earlier)
    good = lambda v: rank(v) >= wanted if or_lower else rank(v) == wanted
    base = dict(source=source, url=url, retrieved_at=now.isoformat(),
                recent=tuple((month_name(i), v) for i, v in sorted(table.items())[-6:]))
    if target in table:
        said = f"{source} has already published {month_name(target)}: {table[target]:+.2f} °C, rank {rank(table[target])}."
        return BaseRate(text=said, decided=said, **base)
    last = max(table)
    gap = target - last
    moves = [table[i] - table[i - gap] for i in sorted(table) if i % 12 == target % 12 and i - gap in table][-CLIMATE_YEARS:]
    if not 1 <= gap <= 2 or len(moves) < MIN_CASES:
        return None
    hits = sum(good(table[last] + m) for m in moves)
    record = max(earlier)
    text = (f"{month_name(last)} was {table[last]:+.2f} °C above normal. The warmest earlier {MONTHS[target % 12].title()} was {record:+.2f} °C. "
            f"Applying the {MONTHS[last % 12][:3].title()} to {MONTHS[target % 12][:3].title()} change of each of the last {len(moves)} years gives "
            f"the YES rank {hits} of {len(moves)} times ({hits / len(moves):.0%}). Source: {source}.")
    return BaseRate(text=text, rate=hits / len(moves), hits=hits, cases=len(moves), **base)


# --- Official sources ---

BEA_PAGE = "https://www.bea.gov/news/{year}/personal-income-and-outlays-{month}-{of}"
SIGNED = r"(?:also )?(increased|decreased|was unchanged|were unchanged)( less than)?(?: ([\d.]+) percent)?"


def parse_bea(text):
    """{'pce_mom', 'core_mom', 'pce_yoy', 'core_yoy'} from the wording of a Personal Income and Outlays release."""
    text = " ".join(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", text)).replace("&nbsp;", " ").split())
    text = re.sub(r"\s+([.,)])", r"\1", text.replace("( ", "("))

    def number(m):
        if m is None:
            return None
        if "unchanged" in m[1] or m[2]:
            return 0.0
        return None if m[3] is None else float(m[3].rstrip(".")) * (-1 if m[1] == "decreased" else 1)
    out = {}
    first_core = re.search(rf"Excluding food and energy, the PCE price index {SIGNED}", text)
    first_all = re.search(rf"(?:[Tt]he )PCE price index (?:for \w+ )?{SIGNED}", text)
    out["pce_mom"], out["core_mom"] = number(first_all), number(first_core)
    year = re.search(rf"From the same month one year ago, the PCE price index (?:for \w+ )?{SIGNED}.{{0,500}}?"
                     rf"Excluding food and energy, the PCE price index {SIGNED} from one year ago", text)
    if year:
        g = year.groups()
        out["pce_yoy"], out["core_yoy"] = number((None, *g[:3])), number((None, *g[3:]))
    if out["core_mom"] is None or any(v is not None and not -5 < v < 15 for v in out.values()):
        return {}
    return {k: v for k, v in out.items() if v is not None}


def bea(now, log):
    """The last three years of first-published figures. Old releases never change, so they are kept on disk."""
    cache = config.OFFICIAL_CACHE / "bea_pce_releases.json"
    known = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    this = month_index(now.year, now.month)
    for i in range(this - 1, this - MONTHLY_CASES - 3, -1):
        key, recent = str(i), i >= this - 3
        if key in known and (known[key] or not recent):
            continue
        released = month_index(i // 12, i % 12 + 1) + 1
        url = BEA_PAGE.format(year=released // 12, month=MONTHS[i % 12], of=i // 12)
        try:
            page = get_text(url).decode("utf-8", "replace")
            known[key] = parse_bea(page)
            if not known[key]:
                log("BEA", f"past values: {month_name(i)}", "release page could not be read")
        except Exception as e:
            if "404" in repr(e):
                known[key] = {}     # not released yet, or published under a combined title
            else:
                log("BEA", f"past values: {month_name(i)}", repr(e)[:200])
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(known, indent=0, sort_keys=True), encoding="utf-8")
    return {int(k): v for k, v in known.items() if v}


def _bea(q, now, log):
    t = q.title.lower()
    which = ("core" if "core" in t else "pce") + ("_yoy" if re.search(r"yoy|year|annual", t) else "_mom")
    data = {i: v[which] for i, v in bea(now, log).items() if which in v}
    name = ("core " if "core" in t else "") + "PCE inflation " + ("over a year" if which.endswith("yoy") else "over one month")
    return monthly(q, Series(name, "BEA, as first published", "https://www.bea.gov/data/personal-consumption-expenditures-price-index",
                             data, "level" if which.endswith("yoy") else "flow"), now)


BLS = "https://api.bls.gov/publicAPI/v1/timeseries/data/"


def _bls(q, now, log):
    t = q.title.lower()
    core, yearly = "core" in t, bool(re.search(r"yoy|year|annual", t))
    if "unemployment" in t:
        series, name, kind = "LNS14000000", "the US unemployment rate", "level"
    elif re.search(r"cpi|inflation", t):
        series = ("CUUR0000SA0" if yearly else "CUSR0000SA0") + ("L1E" if core else "")
        name = f"US {'core ' * core}CPI inflation over {'a year' if yearly else 'one month'}"
        kind = "level" if yearly else "flow"
    else:
        return None
    reply = post_json(BLS, {"seriesid": [series], "startyear": str(now.year - 9), "endyear": str(now.year)})
    raw = {month_index(int(d["year"]), int(d["period"][1:])): float(d["value"])
           for d in reply["Results"]["series"][0]["data"] if d["period"] != "M13" and re.fullmatch(r"[\d.]+", d["value"])}
    if "CPI" in name:
        step = 12 if yearly else 1
        raw = {i: 100 * (v / raw[i - step] - 1) for i, v in raw.items() if i - step in raw}
    return monthly(q, Series(name, "BLS", "https://www.bls.gov/data/", raw, kind, note=" Past values include later revisions."), now)


OECD = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,1.0/{area}..._Z.{adjusted}._T.Y_GE15..M"
        "?startPeriod=2005-01&dimensionAtObservation=AllDimensions&format=csvfile")
COUNTRIES = {"mexico": "MEX", "japan": "JPN", "south korea": "KOR", "canada": "CAN", "australia": "AUS", "germany": "DEU"}


def _oecd(q, now, log):
    t, rules = q.title.lower(), q.criteria.lower()
    country = next((c for c in COUNTRIES if c in t), None)
    if not country or "unemployment" not in t:
        return None
    raw_wanted = "not seasonally adjusted" in rules
    if not raw_wanted and "seasonally adjusted" not in rules:
        return None                 # the rules do not say which of the two figures counts
    url = OECD.format(area=COUNTRIES[country], adjusted="N" if raw_wanted else "Y")
    points = {}
    for r in csv.DictReader(io.StringIO(get_text(url, timeout=40).decode("utf-8-sig"))):
        if r["OBS_VALUE"]:
            points[month_index(*map(int, r["TIME_PERIOD"].split("-")))] = float(r["OBS_VALUE"])
    return monthly(q, Series(f"{country.title()}'s unemployment rate", "OECD", "https://data-explorer.oecd.org/", points, "level",
                             seasonal=raw_wanted, note=" Past values include later revisions."), now)


def _statcan(q, now, log):
    if "gdp" not in q.title.lower() or not re.search(r"mom|month", q.title.lower()):
        return None
    reply = post_json("https://www150.statcan.gc.ca/t1/wds/rest/getDataFromVectorsAndLatestNPeriods",
                      [{"vectorId": 65201210, "latestN": MONTHLY_CASES + 1}])
    raw = {month_index(int(p["refPer"][:4]), int(p["refPer"][5:7])): p["value"] for p in reply[0]["object"]["vectorDataPoint"]}
    growth = {i: 100 * (v / raw[i - 1] - 1) for i, v in raw.items() if i - 1 in raw}
    plain = monthly(q, Series("Canada's monthly GDP growth", "Statistics Canada", "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=3610043401",
                             growth, "flow", note=" Past values include later revisions."), now)
    try:
        from . import official
        newest, past = official.early_gdp(log)
        return after_early_estimate(q, newest, past, plain)
    except Exception as e:
        log("Statistics Canada", f"early estimate: {q.title}", repr(e)[:300])
        return plain


def after_early_estimate(q, newest, past, plain):
    """How often would the first official figure be in range, going by how far past early estimates were off?"""
    limits = value_range(q.title)
    if (plain is None or plain.decided or limits is None or newest["early_month"] != target_month(q) or newest["early"] is None
            or len(past) < MIN_CASES):
        return plain
    misses = [round(first - early, 1) for _, early, first in past]
    hits = sum(fits(newest["early"] + m, limits) for m in misses)
    exact = sum(m == 0 for m in misses)
    text = (f"Statistics Canada's own early estimate for {month_name(newest['early_month'])} is {newest['early']:.1f}% (published {newest['released']}). "
            f"The first official figure matched the early estimate in {exact} of the last {len(misses)} months and was off by up to "
            f"{max(map(abs, misses)):.1f} points in the others. Going by those misses, the figure lands in the YES range {hits} of {len(misses)} "
            f"times ({hits / len(misses):.0%}). Without the early estimate: {plain.text}")
    return replace(plain, text=text, rate=hits / len(misses), hits=hits, cases=len(misses))


H15 = ("https://www.federalreserve.gov/datadownload/Output.aspx?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78&lastobs=8000"
       "&from=&to=&filetype=csv&label=include&layout=seriescolumn")
TENORS = {"1-month": 1, "3-month": 2, "6-month": 3, "1-year": 4, "2-year": 5, "3-year": 6, "5-year": 7, "7-year": 8, "10-year": 9,
          "20-year": 10, "30-year": 11}


def _treasury(q, now, log):
    column = next((TENORS[t] for t in TENORS if re.search(rf"(?<!\d){t}\b", q.title.lower())), None)
    if column is None or "yield" not in q.title.lower():
        return None
    rows = list(csv.reader(io.StringIO(get_text(H15, timeout=40).decode("utf-8-sig"))))
    names = rows[0]
    if q.title and not re.search(rf"\b{next(t for t in TENORS if TENORS[t] == column)}\b", names[column]):
        raise ValueError("the Federal Reserve changed its column order")
    daily = []
    for r in rows:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", r[0] if r else "") and re.fullmatch(r"-?[\d.]+", r[column]):
            daily.append((date.fromisoformat(r[0]), float(r[column])))
    return touches(q, sorted(daily), now, "Federal Reserve H.15 daily Treasury yields", "https://www.federalreserve.gov/releases/h15/")


def _fdic(q, now, log):
    if not re.search(r"\bbank failure|\bbanks? fail", q.title.lower()):
        return None
    reply = get_json("https://api.fdic.gov/banks/failures", dict(fields="NAME,FAILDATE", sort_by="FAILDATE", sort_order="DESC",
                                                                 limit=400, format="json"))
    dates = [datetime.strptime(r["data"]["FAILDATE"], "%m/%d/%Y").date() for r in reply["data"]]
    as_of = datetime.fromisoformat(reply["meta"]["index"]["createTimestamp"].replace("Z", "+00:00")).date()
    return at_least_one(q, dates, as_of, now, "FDIC", "https://www.fdic.gov/resources/resolutions/bank-failures/failed-bank-list/",
                        "a US bank failure")


def _giss(q, now, log):
    table = {}
    page = "https://data.giss.nasa.gov/gistemp/tabledata_v4/GLB.Ts+dSST.csv"
    for r in csv.reader(io.StringIO(get_text(page).decode("utf-8-sig"))):
        if r and re.fullmatch(r"\d{4}", r[0]):
            for m, v in enumerate(r[1:13], 1):
                if re.fullmatch(r"-?\d*\.\d+", v):
                    table[month_index(int(r[0]), m)] = float(v)
    return hottest_rank(q, table, now, "NASA GISTEMP", "https://data.giss.nasa.gov/gistemp/")


# Matched on the agency named in the question's own rules, so the figures are the ones the question settles on.
SOURCES = (("bureau of economic analysis", _bea), ("bureau of labor statistics", _bls), ("inegi", _oecd),
           ("statistics bureau of japan", _oecd), ("statistics korea", _oecd), ("statistics canada", _statcan),
           ("daily treasury par yield", _treasury), ("fdic", _fdic), ("data.giss.nasa.gov", _giss))


def base_rate(q, now, log):
    """Always returns a BaseRate. Anything unknown, unmatched or broken gives 'No base rate found.' and never a guess."""
    rules = q.criteria.lower()
    for agency, find in SOURCES:
        if agency in rules:
            try:
                found = find(q, now, log)
            except Exception as e:
                log("past values", q.title, repr(e)[:300])
                continue
            if found:
                return found
    return BaseRate(text=NONE_FOUND, retrieved_at=now.isoformat())
