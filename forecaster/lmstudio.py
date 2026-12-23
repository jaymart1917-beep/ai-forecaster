"""Starts LM Studio's server and the model for a run, then puts things back as they were. Every command has a time limit."""
import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import requests

from .config import LLM_CONTEXT, LLM_MODEL, LLM_SLOW, LLM_URL


class CannotStart(Exception):
    """LM Studio or the model could not be started. The message is written for the user."""


def find_lms():
    path = shutil.which("lms") or Path.home() / ".lmstudio" / "bin" / "lms.exe"
    if not Path(path).exists():
        raise CannotStart("LM Studio's lms tool was not found. Open LM Studio once, then try again.")
    return str(path)


def lms(*args, limit=30):
    """Run one lms command and return its output. Output goes to a file, as a program that lms leaves running would hold a pipe open."""
    what = "lms " + " ".join(args)
    with tempfile.TemporaryFile() as out:
        try:
            code = subprocess.run([find_lms(), *args], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, timeout=limit,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
        except subprocess.TimeoutExpired:
            raise CannotStart(f"'{what}' did not finish within {limit} seconds.") from None
        except OSError as e:
            raise CannotStart(f"'{what}' could not be run: {e}") from None
        out.seek(0)
        text = out.read().decode("utf-8", "replace").strip()
    if code:
        raise CannotStart(f"'{what}' failed: {text[-300:] or f'exit code {code}'}")
    return text


def read_json(text, opening):
    """lms may print a notice before its JSON."""
    try:
        return json.loads(text[text.index(opening):])
    except ValueError:
        raise CannotStart(f"lms gave an answer that could not be read: {text[:200]!r}") from None


def server_on():
    try:
        return requests.get(f"{LLM_URL}/models", timeout=5).ok
    except requests.RequestException:
        return False


def loaded():
    return {m.get("identifier") for m in read_json(lms("ps", "--json"), "[")}


def answers():
    """One tiny request, to be sure the model really works before any question is researched."""
    try:
        r = requests.post(f"{LLM_URL}/chat/completions", timeout=180, json={
            "model": LLM_MODEL, "max_tokens": 5, "messages": [{"role": "user", "content": "Say OK. /no_think"}]})
        r.raise_for_status()
        return bool(r.json()["choices"])
    except (requests.RequestException, ValueError, KeyError) as e:
        raise CannotStart(f"The model is loaded but does not answer: {e!r}"[:300]) from None


def slow():
    """A warning when the graphics card is far slower than it should be, else None. The forecasts are the same, only later.

    Seen on 2026-12-23: after a start, the card's memory stayed at its resting speed until the PC was restarted."""
    try:
        start = time.monotonic()
        r = requests.post(f"{LLM_URL}/chat/completions", timeout=180, json={
            "model": LLM_MODEL, "max_tokens": 40, "messages": [{"role": "user", "content": "Count from 1 to 50. /no_think"}]})
        r.raise_for_status()
        speed = r.json()["usage"]["completion_tokens"] / (time.monotonic() - start)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None     # only a hint. A model that stops working is noticed by the run itself
    if speed >= LLM_SLOW:
        return None
    return f"The AI is running slowly ({speed:.0f} tokens a second instead of about 30). To fix it, choose Restart in Windows, not Shut down."


@contextmanager
def model(say=print, sleep=time.sleep):
    """Have the model ready inside the `with` block, which is given a warning if it is slow. Only what this started is stopped again."""
    started = ours = False
    try:
        if not server_on():
            say("Starting LM Studio's server")
            started = True
            lms("server", "start", limit=120)
            for _ in range(30):
                if server_on():
                    break
                sleep(2)
            else:
                raise CannotStart("LM Studio's server was started but does not respond.")
        if LLM_MODEL in loaded():
            say("The model was already loaded, so it will stay loaded")
        else:
            say("Loading the model")
            ours = True
            # On the graphics card a reply takes about 10 s instead of 60. A game cannot be running here, so the card is free.
            # The time limit is a safety net: if the PC crashes mid-run, LM Studio unloads the model after an idle hour.
            lms("load", LLM_MODEL, "--identifier", LLM_MODEL, "--context-length", str(LLM_CONTEXT), "--gpu", "max",
                "--ttl", "3600", "-y", limit=300)
        answers()
        warning = slow()
        if warning:
            say(warning)
        yield warning
    finally:
        for wanted, args, done in ((ours, ("unload", LLM_MODEL), "Unloaded the model"), (started, ("server", "stop"), "Stopped the server")):
            if wanted:
                try:
                    lms(*args, limit=60)
                    say(done)
                except CannotStart as e:
                    say(f"Clean-up problem: {e}")
