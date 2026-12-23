"""AI Forecaster desktop app: a normal window showing the local page in app_ui/.

    .venv\\Scripts\\pythonw.exe app.py

The page calls the Api class through pywebview. There is no web server, and the page loads nothing from the internet.
Same approach as the agent-audit-ledger project.
"""
import ctypes
import functools
import os
import re
import sqlite3
import sys
import threading
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from forecaster import db, lmstudio, own, view  # noqa: E402

TITLE = "AI Forecaster"
ERRORS = ROOT / "data" / "app_errors.log"


def log_error(where):
    try:
        ERRORS.parent.mkdir(exist_ok=True)
        with ERRORS.open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {where}\n{traceback.format_exc()}\n")
    except OSError:
        pass


def words_for(e):
    """What the page may show. The full story goes to data/app_errors.log."""
    if isinstance(e, (own.Refused, lmstudio.CannotStart)):
        return str(e)
    if isinstance(e, sqlite3.OperationalError) and "locked" in str(e):
        return "The records are being updated. Try again in a moment."
    return "Something went wrong. The details are in data\\app_errors.log."


def exposed(fn):
    """Give each call its own database connection, and always answer with data or a plain error."""
    @functools.wraps(fn)
    def wrapper(self, *args):
        try:
            con = db.connect()
            try:
                return {"ok": True, "data": fn(self, con, *args)}
            finally:
                con.close()
        except Exception as e:
            if not isinstance(e, own.Refused):
                log_error(fn.__name__)
            return {"ok": False, "error": words_for(e)}
    return wrapper


def progress(line):
    """Turn the forecaster's own messages into something short for the page."""
    line = line.strip()
    if found := re.match(r"(v\d+) run (\d+):", line):
        return f"Asking the AI: version {found[1]}, answer {found[2]}"
    if line in ("Getting the AI ready", "Reading the news", "Checking the facts", "Locking the forecast"):
        return line
    return "Comparing the answers" if line.startswith("=>") else None


class Api:
    """Public methods can be called from the page."""

    def __init__(self):
        self._job = {"state": "idle", "step": "", "done": 0, "title": "", "id": None, "error": None}
        self._lock = threading.Lock()

    @exposed
    def home(self, con):
        return view.home(con)

    @exposed
    def forecasts(self, con):
        return view.forecasts(con)

    @exposed
    def detail(self, con, source, source_id):
        return view.detail(con, source, source_id)

    @exposed
    def scores(self, con):
        return {"auto": view.scores(con, "auto"), "own": view.scores(con, "own")}

    @exposed
    def activity(self, con):
        return view.activity(con)

    @exposed
    def integrity(self, con):
        return view.integrity(con)

    @exposed
    def suggest(self, _con, text):
        return own.suggest_when_free(text)

    @exposed
    def start_forecast(self, _con, form):
        own.build(form)         # shows mistakes in the form at once
        with self._lock:
            if self._job["state"] == "working":
                raise own.Refused("One of your questions is already being forecast. Wait until it is finished.")
            self._job = {"state": "working", "step": "Getting the AI ready", "done": 0, "title": own.tidy(form["question"], 300), "id": None, "error": None}
        threading.Thread(target=self._work, args=(form,), daemon=True).start()
        return True

    def _work(self, form):
        def say(line):
            step = progress(line)
            if step:
                self._job["step"] = step
                self._job["done"] += 1
        con = db.connect()
        try:
            self._job.update(id=own.forecast_when_free(con, form, say), state="done")
        except BaseException as e:      # includes the "stop now" signals, which must not leave the page waiting
            if not isinstance(e, own.Refused):
                log_error("own question")
            self._job.update(state="failed", error=words_for(e))
        finally:
            con.close()

    @exposed
    def job(self, _con):
        return dict(self._job)

    @exposed
    def job_seen(self, _con):
        if self._job["state"] != "working":
            self._job["state"] = "idle"

    @exposed
    def confirm(self, con, source_id, result):
        own.confirm(con, source_id, result)

    @exposed
    def look_up(self, con):
        return own.look_up_when_free(con)

    @exposed
    def open_link(self, _con, url):
        """Open a source in the normal browser. Only web addresses: the text comes from the internet."""
        if not re.match(r"https?://[^\s\"'<>\\]+$", str(url)):
            raise own.Refused("That link cannot be opened.")
        webbrowser.open(url)


def windows_prefers_dark():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def main():
    try:
        import webview
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ai.forecaster.local")
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        webview.create_window(TITLE, url=(ROOT / "app_ui" / "index.html").as_uri(), js_api=Api(), width=1180, height=820, min_size=(860, 600),
                              background_color="#101317" if windows_prefers_dark() else "#f5f6f8", text_select=True)
        webview.start(gui="edgechromium", debug=bool(os.environ.get("FORECASTER_UI_DEBUG")), icon=str(ROOT / "assets" / "ai-forecaster.ico"))
    except Exception:
        log_error("window")
        ctypes.windll.user32.MessageBoxW(None, "The app window could not be opened.\nThe details are in data\\app_errors.log.", TITLE, 0x10)


if __name__ == "__main__":
    main()
