"""Talks to LM Studio on this PC. Nothing is sent to an outside AI service."""
import json
import time

import requests

from .config import LLM_MODEL, LLM_URL

LEANINGS = {"NO": (0, 50), "YES": (50, 100)}


def ask(version, user, seed, timeout=600):
    """Return (reply text, seconds taken)."""
    start = time.monotonic()
    r = requests.post(f"{LLM_URL}/chat/completions", timeout=timeout, json={
        "model": LLM_MODEL, "temperature": version.temperature, "seed": seed, "max_tokens": version.max_tokens,
        "messages": [{"role": "system", "content": version.system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "forecast", "strict": True, "schema": version.schema}}})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"], time.monotonic() - start


def parse(version, text):
    """Return the fields with probability from 0 to 1, or raise ValueError. Never guesses or repairs a number."""
    try:
        d = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"reply was not valid JSON: {e}") from None
    if not isinstance(d, dict):
        raise ValueError("reply was not an object")
    p = d.get("probability_percent")
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 <= p <= 100:
        raise ValueError(f"bad probability: {p!r}")
    if not all(isinstance(d.get(k), str) and d[k].strip() for k in version.text_fields):
        raise ValueError("missing reasoning")
    out = {k: d[k].strip() for k in version.text_fields}
    if version.leaning:
        low, high = LEANINGS.get(d.get("leaning"), (1, 0))
        if not low - version.leaning_margin <= p <= high + version.leaning_margin:
            raise ValueError(f"contradiction: said {d.get('leaning')!r} but gave {p:g}%")
        out["leaning"] = d["leaning"]
    return {**out, "probability": p / 100}


def model_info():
    """What LM Studio reports about the model file and how it is loaded. Missing details are recorded as unknown."""
    info = {"name": LLM_MODEL, "server": "LM Studio"}
    try:
        r = requests.get(f"{LLM_URL.removesuffix('/v1')}/api/v0/models/{LLM_MODEL}", timeout=10)
        r.raise_for_status()
        d = r.json()
        info |= {k: d.get(k) for k in ("quantization", "arch", "compatibility_type", "loaded_context_length")}
    except (requests.RequestException, ValueError) as e:
        info["details_unavailable"] = repr(e)[:200]
    return info
