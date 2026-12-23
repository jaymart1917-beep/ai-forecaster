"""Finds news about one question: publishers' own topic feeds and search feeds, for the names in its title.

Every address here was checked on 23 Dec 2026 against the site's robots.txt. Only the headline and the publisher's own feed summary are
used, as with the other feeds. This reader may be repaired. Which articles count is still decided by relevance.py.
"""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

import requests

from . import db, news
from .dedupe import GENERIC_ENTITIES, STOP
from .http import get_text

GUARDIAN = {"world": ("world",), "economics": ("business", "world"), "business": ("business", "technology"), "tech": ("technology", "business"),
            "science": ("science", "environment", "world"), "own": ("world", "business", "technology")}
TOPIC = (       # {} is a name such as 'panama-canal'
    ("TechCrunch", "https://techcrunch.com/tag/{}/feed/", {"tech", "business", "own"}),
    ("Ars Technica", "https://arstechnica.com/tag/{}/feed/", {"tech", "business", "science", "own"}),
    ("Times of Israel", "https://www.timesofisrael.com/topic/{}/feed/", {"world"}),
)
SEARCH = (      # {} is a phrase such as 'panama+canal'
    ("gCaptain", "https://gcaptain.com/?s={}&feed=rss2", {"economics", "world"}),
    ("SpaceNews", "https://spacenews.com/?s={}&feed=rss2", {"science"}),
    ("9to5Google", "https://9to5google.com/?s={}&feed=rss2", {"tech"}),
    ("Electrek", "https://electrek.co/?s={}&feed=rss2", {"tech", "business"}),
    ("Carbon Brief", "https://www.carbonbrief.org/?s={}&feed=rss2", {"science"}),
    ("Mexico News Daily", "https://mexiconewsdaily.com/?s={}&feed=rss2", {"economics", "world"}),
)
MAX_NAMES, MAX_REQUESTS = 4, 24
SKIP = STOP | GENERIC_ENTITIES | {"will", "yes", "no", "next"}


def names(title):
    """Runs of capitalised words, longest first: 'Will Jensen Huang leave NVIDIA?' gives ['Jensen Huang', 'NVIDIA']."""
    title = re.sub(r"['’]s\b", "", title)
    runs, run = [], []
    for w in re.findall(r"[^\W_][\w.&-]*|[^\w\s]", title) + ["."]:
        if w[0].isupper() and w.lower().strip(".") not in SKIP:
            run.append(w.strip("."))
        elif run:
            runs.append(" ".join(run))
            run = []
    parts = [w for r in runs if " " in r for w in r.split() if len(w) > 3]
    return list(dict.fromkeys(sorted(runs, key=lambda r: -r.count(" ")) + parts))[:MAX_NAMES]


def addresses(q):
    """[(publisher, address)], most specific names first."""
    found = []
    for name in names(q.title):
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        found += [("Guardian topic", f"https://www.theguardian.com/{part}/{slug}/rss") for part in GUARDIAN.get(q.category, ("world",))]
        found += [(who, url.format(slug)) for who, url, fits in TOPIC if q.category in fits]
        found += [(who, url.format(quote_plus(name))) for who, url, fits in SEARCH if q.category in fits]
    return found[:MAX_REQUESTS]


def search(q, log):
    def one(item):
        who, url = item
        try:
            return news.parse_feed(who, get_text(url), db.utcnow())
        except requests.HTTPError as e:
            if e.response is None or e.response.status_code not in (404, 410):      # most names have no topic page, which is fine
                log(who, f"topic feed: {q.title}", repr(e)[:300])
        except Exception as e:
            log(who, f"topic feed: {q.title}", repr(e)[:300])
        return []

    with ThreadPoolExecutor(4) as pool:
        batches = list(pool.map(one, addresses(q)))
    return list({a.url: a for batch in batches for a in batch}.values())
