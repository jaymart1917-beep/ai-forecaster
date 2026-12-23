"""Plain Python checks on each v4 reply. A reply that fails is kept on record with the reason, but not counted."""
import re

MOVE = 0.05                 # further from the starting point than this needs a named article
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
CITED = re.compile(r"\[(\d+)\]|\b[Aa]rticles?\s+\[?(\d+)")
SENTENCE = re.compile(r"(?<=[.!?])\s+")
# "No case has been reported" when all it knows is that its own articles mention none.
SILENCE = re.compile(r"\b(?:no|zero)\b[^.,;]{0,80}?\b(?:has|have|had|was|were|is|are)\b(?: \w+)? (?:reported|detected|confirmed|recorded|seen|found)\b"
                     r"|\b(?:lack|absence) of (?:any |new |recent |reported )*(?:\w+ )?(?:activity|announcements?|reports?|cases?|news|actions?)\b", re.I)
# These words show the reply knows the limits of what it was told.
LIMITED = re.compile(r"articles?|sources?|evidence provided|information (?:given|provided)|since (?:the question|it) (?:was )?opened|\bnew\b|\badditional\b"
                     r"|\banother\b|\bfurther\b|\bif\b|\bwould\b|not (?:yet )?(?:been )?(?:released|published)", re.I)
DOWN = r"downward|declin\w+|falling|decreasing|dropping"
UP = r"upward|rising|increasing|climbing"


def trend(recent):
    """+1, -1 or 0: which way the latest official values went overall. 0 means no clear direction."""
    values = [v for _, v in recent]
    if len(values) < 3 or values[0] == values[-1]:
        return 0
    up = values[-1] > values[0]
    return (1 if up else -1) if sum((b > a) if up else (b < a) for a, b in zip(values, values[1:])) >= 2 else 0


def problem(reply, prompt, articles, base):
    """Why this reply cannot be trusted, or None. `prompt` is everything the model was shown."""
    text = " ".join(reply[k] for k in ("status_quo", "case_yes", "case_no", "adjustment"))
    p = reply["probability"]
    known = {n.replace(",", "") for n in NUMBER.findall(prompt)} | {f"{100 * p:g}"}
    cited = {int(a or b) for a, b in CITED.findall(text)}
    if any(not 1 <= n <= articles for n in cited):
        return f"cited an article that does not exist: {sorted(cited)}"
    invented = [n for n in NUMBER.findall(CITED.sub(" ", text)) if n.replace(",", "") not in known]
    if invented:
        return f"used a number that is in none of its sources: {', '.join(invented[:3])}"
    way = trend(base.recent)
    wrong = {1: DOWN, -1: UP}.get(way)
    m = wrong and re.search(rf"\b(?:trend of (?:{wrong})|(?:{wrong}) (?:trend|unemployment|inflation|rates?|growth))\b", text, re.I)
    if m:
        return f"said '{m[0]}', but the official values went {'up' if way > 0 else 'down'}"
    for sentence in SENTENCE.split(text):
        if SILENCE.search(sentence) and not LIMITED.search(sentence):
            return f"treated silence as proof: '{sentence.strip()[:160]}'"
    if base.rate is not None and abs(p - base.rate) > MOVE and not CITED.search(reply["adjustment"]):
        return f"moved from the {base.rate:.0%} starting point to {p:.0%} without naming an article"
    return None
