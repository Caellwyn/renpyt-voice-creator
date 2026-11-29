"""Getting the machine ready from the app's opening page.

The speech environments and models come from the same `voicecreator setup`
command a terminal would run, started as its own process with its output in
a log file the page follows. It can't be a job: jobs belong to a project's
database, and this runs before any project exists. The director model comes
from Ollama's own download, followed here as it goes.
"""
import json
import os
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from . import db, gpu, settings

_setup: subprocess.Popen | None = None
_lock = threading.Lock()
_pull: dict = {"running": False, "model": None, "status": None, "completed": 0, "total": 0, "error": None}


def log_path() -> Path:
    return db.projects_root() / "setup.log"


def start_setup(whisper: bool = False) -> dict:
    """Start `voicecreator setup` (with --whisper, Whisper too), unless it is running already."""
    global _setup
    with _lock:
        if _setup is not None and _setup.poll() is None:
            return setup_status()
        # Engine workers keep files in the environments open, and Windows won't
        # let an install replace an open file.
        gpu.shutdown()
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        log = open(path, "w", encoding="utf-8")
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        command = [sys.executable, "-m", "voicecreator", "setup"] + (["--whisper"] if whisper else [])
        _setup = subprocess.Popen(command, stdout=log,
                                  stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, creationflags=flags)
    return setup_status()


def setup_status() -> dict:
    """Whether setup is running, how it ended, and the end of what it printed."""
    running = _setup is not None and _setup.poll() is None
    text = ""
    try:
        with open(log_path(), "rb") as f:
            f.seek(0, 2)
            f.seek(max(f.tell() - 6000, 0))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        pass
    return {"running": running, "started": _setup is not None,
            "exit_code": None if running or _setup is None else _setup.returncode,
            "log": last_lines(text)}


def last_lines(text: str, n: int = 12) -> list[str]:
    """The end of a log as it would look on screen. Download bars redraw their
    line with carriage returns, so each line keeps only its last state; the
    line ending itself (\r\n on Windows) is not a redraw."""
    lines = [line.removesuffix("\r").split("\r")[-1] for line in text.split("\n")]
    return [line for line in lines if line.strip()][-n:]


def start_pull(model: str | None = None) -> dict:
    """Ask Ollama to download the director model, following its progress."""
    cfg = settings.load()["ollama"]
    model = model or cfg["model"]
    with _lock:
        if _pull["running"]:
            return dict(_pull)
        _pull.update(running=True, model=model, status="Starting…", completed=0, total=0, error=None)
    threading.Thread(target=_pull_run, args=(cfg["url"], model), daemon=True).start()
    return dict(_pull)


def _pull_run(url: str, model: str):
    request = urllib.request.Request(url.rstrip("/") + "/api/pull", data=json.dumps({"model": model}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:
            for raw in resp:
                event = json.loads(raw or b"{}")
                if event.get("error"):
                    raise RuntimeError(event["error"])
                _pull.update(status=event.get("status"), completed=event.get("completed", _pull["completed"]),
                             total=event.get("total", _pull["total"]))
    except Exception as exc:
        _pull.update(error=f"Ollama couldn't download {model}: {exc}")
    finally:
        _pull["running"] = False


def pull_status() -> dict:
    return dict(_pull)
