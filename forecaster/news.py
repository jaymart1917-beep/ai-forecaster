"""Find recent articles for a question. Only the headline and the publisher's own feed summary are used."""
import html
import math
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from . import db
from .config import (FEEDS, FULL_TEXT, FULL_TEXT_CHARS, GDELT_PAUSE, MAX_ARTICLES, NEWS_DAYS, OFFICIAL, OFFICIAL_DAYS,
                     OFFICIAL_SUMMARY_CHARS, SUMMARY_CHARS)
from .dedupe import STOP, _stem, entities, tokens
from .http import get_json, get_text
from .safety import article_problem

RULE_WORDS = {"yes", "no", "market", "et", "am", "pm", "question"}
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"


@dataclass(frozen=True)
class Article:
    url: str
    source: str
    title: str
    summary: str
    published_at: datetime
    retrieved_at: datetime


def _clean(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(text or ""))).split())


def _date(text):
    for parse in (parsedate_to_datetime, lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))):
        try:
            d = parse(text.strip())
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError, AttributeError):
            continue
    return None


def parse_feed(source, content, retrieved_at):
    """Handles RSS, RDF and Atom. Entries with no date are skipped, since their age is unknown."""
    if b"<!ENTITY" in content:
        raise ValueError("feed defines XML entities, refused")
    found, limit = [], OFFICIAL_SUMMARY_CHARS if source in OFFICIAL else SUMMARY_CHARS
    for item in ET.fromstring(content).iter():
        if item.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        f = {}
        for child in item:
            name = child.tag.rsplit("}", 1)[-1]
            f.setdefault(name, child.get("href") if name == "link" and child.get("href") else "".join(child.itertext()))
        published = _date(f.get("pubDate") or f.get("published") or f.get("date") or f.get("updated"))
        title, url = _clean(f.get("title")), (f.get("link") or "").strip()
        if title and url.startswith("http") and published:
            summary = _clean(f.get("description") or f.get("summary"))
            found.append(Article(url, source, title, summary[:limit], published, retrieved_at))
    return found


def fetch_feeds(log, feeds=None):
    def one(item):
        name, url = item
        try:
            return parse_feed(name, get_text(url), db.utcnow())
        except Exception as e:
            log(name, "news feed", repr(e)[:300])
            return []

    with ThreadPoolExecutor(8) as pool:
        batches = list(pool.map(one, (feeds or FEEDS).items()))
    return list({a.url: a for batch in batches for a in batch}.values())


class Gdelt:
    """GDELT is a bonus source: polite pacing, and it gives up for the run after two refusals."""

    def __init__(self, log):
        self.log, self.refusals, self.last = log, 0, 0.0

    def search(self, question):
        names = sorted(entities(question.title), key=len, reverse=True)[:2]
        if self.refusals >= 2 or not names:
            return []
        time.sleep(max(0, self.last + GDELT_PAUSE - time.monotonic()))
        try:
            data = get_json(GDELT, dict(query=" ".join(names) + " sourcelang:english", mode="artlist", maxrecords=25,
                                        timespan="14d", format="json"), tries=1, timeout=12)
        except Exception as e:
            self.refusals += 1
            self.log("GDELT", question.title, repr(e)[:300])
            return []
        finally:
            self.last = time.monotonic()
        now, out = db.utcnow(), []
        for a in data.get("articles", []):
            try:
                seen = datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                out.append(Article(a["url"], a["domain"], _clean(a["title"]), "", seen, now))
            except (KeyError, ValueError):
                continue
        return out


def is_recent(a, now):
    days = OFFICIAL_DAYS if a.source in OFFICIAL else NEWS_DAYS
    return now - timedelta(days=days) <= a.published_at <= now + timedelta(hours=1)


def screen(articles, now):
    """Split into usable articles and (article, reason) pairs."""
    good, bad = [], []
    for a in articles:
        if is_recent(a, now):
            why = article_problem(f"{a.title}. {a.summary}")
            bad.append((a, why)) if why else good.append(a)
    return good, bad


def key_terms(criteria):
    """Names used at least twice in the rules, e.g. 'Personal Income and Outlays' for a PCE question."""
    names = [_stem(w.lower()) for w in re.findall(r"(?<=[a-z,(] )[A-Z][^\W\d_]+", criteria)]
    return {w for w, n in Counter(names).items() if n >= 2 and w not in RULE_WORDS and w not in STOP}


def pick(question, articles, limit=MAX_ARTICLES):
    """Rank by rare words shared with the question title; newer wins ties. Rarer words count for more."""
    bags = [(a, tokens(a.title), tokens(a.summary)) for a in articles]
    seen_in = Counter(w for _, t, s in bags for w in t | s)
    weight = lambda w: math.log((len(bags) + 1) / (seen_in[w] + 0.5))
    wanted = tokens(question.title)
    names = entities(question.title) & wanted
    rules = key_terms(question.criteria) - wanted
    scored = []
    for a, title, summary in bags:
        hits, extra = wanted & (title | summary), rules & (title | summary)
        # One shared common word means nothing: need two title words including a name, or strong rule matches.
        direct = len(hits) >= 2 and (not names or hits & names)
        if not direct and not (hits and len(extra) >= 3):
            continue
        score = sum(weight(w) * (1.5 if w in title else 1) for w in hits) + sum(0.5 * weight(w) for w in extra)
        scored.append((score, a.published_at, a))
    scored.sort(key=lambda x: (-x[0], -x[1].timestamp()))
    chosen, titles = [], []
    for _, _, a in scored:
        words = tokens(a.title)
        if any(len(words & t) >= 0.7 * len(words | t) for t in titles):
            continue
        chosen.append(a)
        titles.append(words)
        if len(chosen) == limit:
            break
    return sorted(chosen, key=lambda a: a.published_at, reverse=True)


def page_text(question, content):
    """The paragraphs of an official release that best match the question, in their original order."""
    raw = re.findall(r"<(?:p|li)\b[^>]*>(.*?)</(?:p|li)>", content.decode("utf-8", "replace"), re.S | re.I)
    paragraphs = [p for p in dict.fromkeys(map(_clean, raw)) if len(p) >= 60 and not article_problem(p)]
    wanted = tokens(question.title) | tokens(question.criteria)
    ranked = sorted(range(len(paragraphs)), key=lambda i: (-len(wanted & tokens(paragraphs[i])), i))
    kept, size = [], 0
    for i in ranked:
        if size + len(paragraphs[i]) <= FULL_TEXT_CHARS:
            kept.append(i)
            size += len(paragraphs[i])
    return "\n".join(paragraphs[i] for i in sorted(kept))


def add_full_text(question, articles, log):
    """Replace the short feed summary with the release itself, for government sources only."""
    out = []
    for a in articles:
        if a.source in FULL_TEXT:
            try:
                text = page_text(question, get_text(a.url))
                a = replace(a, summary=text, retrieved_at=db.utcnow()) if text else a
            except Exception as e:
                log(a.source, f"full text: {a.url}", repr(e)[:300])
        out.append(a)
    return out
