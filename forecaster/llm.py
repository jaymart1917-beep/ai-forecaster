"""Talks to LM Studio on this PC. Nothing is sent to an outside AI service."""
import json
import time

import requests

from .config import LLM_MODEL, LLM_URL

LEANINGS = {"NO": (0, 50), "YES": (50, 100)}


def ask(version, user, seed, timeout=600):
    """Return (reply text, seconds taken)."""
    start = time.monotonic()
    messages, notes = [{"role": "system", "content": version.system}, {"role": "user", "content": user}], ""
    if getattr(version, "think_tokens", 0):
        notes = think(version, messages, seed, timeout)
        messages += [{"role": "assistant", "content": f"My notes:\n{notes}"}, {"role": "user", "content": version.after_thinking}]
    r = requests.post(f"{LLM_URL}/chat/completions", timeout=timeout, json={
        "model": LLM_MODEL, "temperature": version.temperature, "seed": seed, "max_tokens": version.max_tokens, "messages": messages,
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "forecast", "strict": True, "schema": version.schema}}})
    r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    if notes:       # kept with the reply, so the thinking behind a number stays on record
        try:
            text = json.dumps({**json.loads(text), "thinking": notes}, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError):
            pass    # parse() reports the broken reply
    return text, time.monotonic() - start


def think(version, messages, seed, timeout):
    """Let the model think freely first. A fixed reply format switches its thinking off, so this is a request of its own.

    Thinking that runs past the limit is cut off. The model then answers from the notes it has."""
    asked = [{**m, "content": m["content"].replace("/no_think", "").rstrip()} for m in messages]
    asked[-1]["content"] += "\n\n" + version.think_first
    r = requests.post(f"{LLM_URL}/chat/completions", timeout=timeout, json={
        "model": LLM_MODEL, "temperature": version.temperature, "seed": seed, "max_tokens": version.think_tokens, "messages": asked})
    r.raise_for_status()
    m = r.json()["choices"][0]["message"]
    # Depending on its settings, LM Studio returns the thinking in a field of its own or between tags.
    notes = f"{m.get('reasoning_content') or m.get('reasoning') or ''}\n{m.get('content') or ''}"
    notes = notes.replace("<think>", "").replace("</think>", "").strip()
    if not notes:
        raise ValueError("the model returned no thinking")
    return notes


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
