"""Near-duplicate detection using plain word overlap, so every decision can be explained."""
import re
from datetime import timedelta

ALIASES = {
    "iranian": "iran", "iranians": "iran", "russian": "russia", "israeli": "israel", "ukrainian": "ukraine",
    "chinese": "china", "american": "us", "usa": "us", "america": "us", "venezuelan": "venezuela",
    "cuban": "cuba", "taiwanese": "taiwan", "european": "eu", "syrian": "syria", "japanese": "japan",
    "collapse": "fall", "acquisition": "acquire", "purchase": "acquire", "buy": "acquire",
    "leave": "out", "resign": "out", "removed": "out", "ousted": "out",
    "resignation": "out", "removal": "out", "cease": "out", "departure": "out", "fired": "out", "slash": "cut", "lower": "cut",
}
MONTHS = ("january february march april may june july august september october november december "
          "jan feb mar apr jun jul aug sep sept oct nov dec").split()
STOP = set("""a an the will would be is are was does did do has have had of in on at to for from by before after until
end start and or any this that its it with as than another new year month week day during within least most more less
into over under between whether there their his her out? eoy q1 q2 q3 q4""".split()) | set(MONTHS)
GENERIC_ENTITIES = {"us", "eu", "president", "ai", "ceo", "ipo", "gdp", "cpi"} | set(MONTHS)


def _normalise(text):
    text = re.sub(r"\bU\.?S\.?(?:A\.?)?(?=\W|$)|\bUnited States\b", "us", text)
    text = re.sub(r"\bFederal Reserve\b", "fed", text, flags=re.I)
    return re.sub(r"['’]s\b", "", text)


def _stem(word):
    word = ALIASES.get(word, word)
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4 and not word.endswith("ss"):
            word = word[: -len(suffix)]
            break
    word = word[:-1] if word.endswith("e") and len(word) > 4 else word
    return ALIASES.get(word, word)


def tokens(title):
    """Content words, minus dates and numbers: '4%' vs '4.5%' variants should still match."""
    words = re.findall(r"[^\W\d_]+", _normalise(title).lower())
    return {_stem(w) for w in words if w not in STOP}


def entities(title):
    """Capitalised names, ignoring the first word and generic ones such as 'US'."""
    words = re.findall(r"[^\W\d_]+", _normalise(title))
    names = {w.lower() for i, w in enumerate(words) if i > 0 and w[0].isupper()}
    if words and words[0].lower() not in STOP and words[0][0].isupper():
        names.add(words[0].lower())
    return {_stem(n) for n in names if n not in STOP} - GENERIC_ENTITIES


def similarity(a, b):
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def is_duplicate(a, b):
    """a and b are Questions."""
    if a.source == b.source and (a.source_id == b.source_id or a.event_key == b.event_key):
        return True
    if abs(a.closes_at - b.closes_at) > timedelta(days=10):
        return False  # the same recurring question in a different period is a different question
    ta, tb = tokens(a.title), tokens(b.title)
    if not ta or not tb:
        return False
    shared, sim = ta & tb, len(ta & tb) / len(ta | tb)
    if sim >= 0.6 or (min(len(ta), len(tb)) >= 3 and shared in (ta, tb)):
        # Same template, different subject ("strike on Mexico" / "strike on Cuba") is not a duplicate.
        ea, eb = entities(a.title), entities(b.title)
        return not (ea - eb and eb - ea) or sim >= 0.8
    return sim >= 0.4 and len(shared) >= 2 and bool(entities(a.title) & entities(b.title))
