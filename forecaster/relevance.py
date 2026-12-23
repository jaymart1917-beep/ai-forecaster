"""Decides in plain Python which articles are about a question. The local model proved unreliable at this.

An article counts when it shares enough of the question's key words, weighted so rare words matter more, including the names.
"""
import math
import re
from collections import Counter

from .dedupe import GENERIC_ENTITIES, entities, tokens
from .news import key_terms

MIN_NAMES, MIN_WORDS = 0.55, 0.45       # share of the names' weight, and of all key words' weight
MIN_NO_NAMES = 0.7                      # stricter when the question names nobody and nothing
MIN_WEIGHT = 4                          # a question whose only key word is as common as "AI" matches nothing
PER_PUBLISHER = 3
# Words that say what kind of question it is, not what it is about.
PLAIN = tokens("""announce announced announcement release released resolve happen again next any other best most fully formally through
continue continues higher lower highest lowest above below equal rate growth increase decrease rise fall mom yoy index case cases detected
outside inside time amount number total part still when first second third fourth fifth sixth reach hit exceed close solve solved join visit
visits model formal official officially person record rank cut out vs versus percent percentage people us problem""") | {"mo", "yo", "us", "no"}


def words(text):
    """Content words. 'FrontierMath' also counts as 'Frontier Math', and 'S&P' as one word."""
    text = re.sub(r"\bS\s?&(?:amp;)?\s?P\b", "SandP", text)
    return {w for w in tokens(text) | tokens(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)) if len(w) > 1}


def key_words(q):
    """(names, all key words) of a question title."""
    title = re.sub(r"\([A-Z]{2,5}\)", " ", q.title)                      # stock tickers in brackets
    title = re.sub(r"\bS\s?&\s?P\b", "SandP", title)
    every = {w for w in tokens(title) if len(w) > 1} - PLAIN
    return (entities(title) & every) - GENERIC_ENTITIES, every


def spelled_out(q, text):
    """Abbreviations in the title that the text writes in full, e.g. MERS as 'Middle East Respiratory Syndrome'."""
    found = set()
    for short in set(re.findall(r"\b[A-Z]{2,6}\b", q.title)):
        rest = [f"[{c}{c.lower()}]" for c in short[1:]] if len(short) > 3 else list(short[1:])     # 'UN' must not match 'Until now'
        if re.search(r"\b" + r"[\w'’]*[\s-]+".join([short[0], *rest]) + r"[\w'’]*", text):
            found |= tokens(short)
    return found


class Relevance:
    """Word weights come from everything fetched in this run, so they are the same for every question."""

    def __init__(self, articles):
        self.bags = {id(a): words(f"{a.title} {a.summary}") for a in articles}
        self.seen_in, self.size = Counter(w for b in self.bags.values() for w in b), len(articles)

    def weight(self, w):
        return math.log((self.size + 1) / (self.seen_in[w] + 0.5))

    def score(self, q, a):
        """0 when the article is not about the question, otherwise the share of the key words' weight it covers."""
        names, every = key_words(q)
        if sum(map(self.weight, every)) < MIN_WEIGHT:
            return 0.0
        text = f"{a.title}. {a.summary}"
        has = (self.bags.get(id(a)) or words(text)) | spelled_out(q, text)
        share = lambda group: sum(self.weight(w) for w in group & has) / sum(map(self.weight, group)) if group else 1.0
        if share(names) < MIN_NAMES or share(every) < (MIN_WORDS if names else MIN_NO_NAMES):
            return 0.0
        if len(every) == 1 and not every & words(a.title) and sum(w in every for w in map(_one, re.findall(r"\w+", text))) < 2:
            return 0.0              # one passing mention of the only key word
        if len(every) >= 2 and len(every & has) < 2:
            return 0.0
        return share(every) + 0.5 * share(every & words(a.title)) * bool(every & words(a.title))


def _one(word):
    return next(iter(tokens(word)), "")


def is_named_release(q, a):
    """An agency's own release that the question's rules name, e.g. 'Personal Income and Outlays'."""
    title = tokens(re.split(r"[,:(]", a.title)[0])
    return len(title) >= 2 and title <= tokens(q.criteria) and len(title & key_terms(q.criteria)) >= 1
