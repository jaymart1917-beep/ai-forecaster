"""How often do questions like this one end in YES? Counted in Python from finished questions, as a starting point for v5.

NOT IN USE: v5 is an unfinished experiment (PLAN.md, Phase 3c). Once v5 locks a forecast, any edit here needs a new version.
"""
import math
import re
from collections import Counter
from datetime import datetime, timedelta
from functools import lru_cache

from .filters import MONTHS, ONE_DAY
from .history import BaseRate

MIN_CASES, MIN_EVENTS = 40, 8       # fewer past questions, or fewer separate stories, than this is not a starting point
MAX_DAYS = 60
AGES = ((7, "less than a week"), (21, "1 to 3 weeks"), (60, "3 weeks to 2 months"), (math.inf, "more than 2 months"))
AGE_PULL, NEAR_PULL = 20, 5         # how many cases the step before counts for
NEAREST, MIN_LIKENESS = 25, 0.25
SOURCE = "finished Polymarket questions"
_DATE = rf"\b(?:{'|'.join(m[:3].lower() for m in MONTHS)})[a-z]*\.? \d{{1,2}}(?:st|nd|rd|th)?\b|\b20\d\d\b"
_BANK = r"\bbps\b|basis points|interest rates?|policy rate|repo rate|overnight rate|cash rate|base rate|rate (?:cut|hike)"
_VERSION = r"\([^)]*\)|\b(?!Will\b)[A-Z][A-Za-z]*[- ]v?\d+(?:\.\d+)*\b(?!%)"        # (6.3+), GPT-5.5, Claude 5, Flight Test 16
COMMON = {"will", "the", "for", "and", "before", "after", "with", "from"} | {m.lower() for m in MONTHS}
_NOT = re.compile(r"\bno\b|\bnot\b|n['’]t\b|\bwithout\b", re.I)

# The first match wins. The words on the left complete the sentence "questions about ...".
KINDS = (
    ("a central bank leaving its rate unchanged", rf"no change.*(?:{_BANK}|meeting|decision)|(?:{_BANK}).*unchanged|\bbank\b.*\b(?:hold|pause|maintain)s?\b.*\bmeeting"),
    ("a central bank changing its rate", _BANK),
    ("what ranks first, second or so on", r"\b(?:largest|biggest|best|highest|hottest|richest|most|top)\b|#\d|\b(?:second|third|\d(?:st|nd|rd|th))[- ](?:best|largest|hottest)"),
    ("something staying as it is", r"\b(?:continues?|remains?|still|stays?)\b|\bthrough (?:%s)" % "|".join(m.lower() for m in MONTHS)),
    ("someone leaving a job", r"\b(?:out (?:as|by|before|of)|leaves?|leaving|resigns?|steps? down|fired|ousted|removed as|resignation|removal|departure|departs?|cease to be)\b"),
    ("a figure landing on one exact value or in a narrow range", r"\bbetween\b.*\d.*\band\b.*\d|\d ?[-–] ?\d|\bbe (?:exactly )?-?[$€£]?\d[\d.,]*%?(?![\w.,%+]| or )"),
    ("a figure passing a level", r"\d[\d.,]*[%+kmb]*\+? or (?:more|less|higher|lower|above|below|fewer)|\d\+|\b(?:above|below|over|under|at least|at most|more than|less than|fewer than|reach|hits?|exceeds?)\b.*\d"),
    ("something happening on one named day", None),
    ("who wins a vote or is chosen", r"\b(?:wins?|elected|re-elected|nominees?|nominated|nomination|appointed)\b"),
    ("a product or document being released", r"\b(?:releases?|released|launch(?:es|ed)?|available|unveils?|unveiled|publish(?:es|ed)?)\b"),
    ("a deal, a meeting or talks", r"\b(?:ceasefire|deal|agreements?|agrees?|treaty|peace|meets?|meetings?|talks?|summit|sign(?:s|ed)?|visits?)\b"),
    ("military action", r"\b(?:strikes?|attacks?|invades?|invasion|military|captures?|targets?|clash|enters?|blockade)\b"),
    ("something happening by a date", r"\b(?:by|before|in)\b"),
)


@lru_cache(maxsize=20000)
def kind_of(title):
    text = title.lower()
    # Dates and version numbers are not figures. Dates go first, as 'December 31' also looks like a version.
    plain = re.sub(_VERSION, " ", re.sub(_DATE, " ", title, flags=re.I)).lower()
    for name, pattern in KINDS:
        if pattern is None:
            if ONE_DAY.search(title):
                return name
        elif re.search(pattern, text if name in ("something staying as it is", "something happening by a date") else plain):
            return name
    return None


def age_band(days):
    return next(i for i, (limit, _) in enumerate(AGES) if days < limit)


@lru_cache(maxsize=20000)
def words(title):
    return frozenset(w for w in re.findall(r"[a-z]{3,}", title.lower()) if w not in COMMON)


def says_not(title):
    """'Will X not happen?' is the opposite of 'Will X happen?'. A rate left unchanged is a kind of its own, so it is not turned round."""
    return kind_of(title) != KINDS[0][0] and bool(_NOT.search(title))


def likeness(title, rows):
    """How close each past title is in wording, 0 to 1. Rare words count for more than common ones."""
    seen = [words(r["title"]) for r in rows]
    count = Counter(w for ws in seen for w in ws)
    weight = lambda w: math.log(len(rows) / count[w]) ** 2 if count[w] else math.log(len(rows)) ** 2
    size = lambda ws: math.sqrt(sum(map(weight, ws))) or 1
    mine = words(title)
    return [sum(map(weight, mine & ws)) / size(mine) / size(ws) for ws in seen]


def starting_point(q, now, past):
    """A BaseRate from past questions that were still open with the same number of days left, or None.

    It starts from questions of the same kind, then leans on those that had been open about as long, as an event that has not happened
    in months seldom happens in the last days, and on those with the most similar wording. Each step counts for more the more cases it has.
    """
    name, left = kind_of(q.title), max(1, round((q.closes_at - now).total_seconds() / 86400))
    if name is None or left > MAX_DAYS:
        return None
    live = []
    for r in past["rows"]:
        at, opened = datetime.fromisoformat(r["closes"]) - timedelta(days=left), datetime.fromisoformat(r["opened"])
        if opened < at < datetime.fromisoformat(r["ended"]):
            live.append((r, kind_of(r["title"]), age_band((at - opened).days)))
    cases = [(r, band) for r, kind, band in live if kind == name]
    events = len({r["event"] for r, _ in cases})
    if len(cases) < MIN_CASES or events < MIN_EVENTS:
        return None
    turned = says_not(q.title)
    yes = lambda r: r["yes"] != (says_not(r["title"]) != turned)        # count the answer that matches this question's wording
    hits = sum(yes(r) for r, _ in cases)
    rate = hits / len(cases)
    text = (f"Of {len(cases)} finished questions about {name}, from {events} separate stories in the last year, that were still open "
            f"{left} day{'s' * (left > 1)} before closing, {hits} ended in {'the answer that would be YES here' if turned else 'YES'} ({rate:.0%}).")
    if q.opened_at and q.source != "own":       # the user's own questions are always new, which says nothing about the event
        mine = age_band((now - q.opened_at).days)
        same = [r for r, band in cases if band == mine]
        if same:
            n = sum(map(yes, same))
            rate = (n + AGE_PULL * rate) / (len(same) + AGE_PULL)
            text += f" Of the {len(same)} that had been open for {AGES[mine][1]} by then, {n} did ({n / len(same):.0%})."
    near = sorted(((v, i) for i, v in enumerate(likeness(q.title, [r for r, _, _ in live])) if v > MIN_LIKENESS), reverse=True)[:NEAREST]
    if near:
        n = sum(yes(live[i][0]) for _, i in near)
        rate = (sum(v * yes(live[i][0]) for v, i in near) + NEAR_PULL * rate) / (sum(v for v, _ in near) + NEAR_PULL)
        text += f" Of the {len(near)} with the most similar wording, {n} did."
    text += f" Weighed together, that gives {rate:.0%}. These are similar kinds of question, not the same event."
    return BaseRate(text=text, rate=rate, hits=hits, cases=len(cases), source=SOURCE, url="https://polymarket.com", retrieved_at=past["fetched_at"])
