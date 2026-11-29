"""App-wide settings: one JSON file beside the projects.

They describe this machine (where each engine's Python lives, how to reach
Ollama), so they aren't part of any one project.
"""
import copy
import json
import sys

from . import db

DEFAULTS = {
    "envs": {
        # Each engine family runs in its own Python environment. "python" is
        # that environment's interpreter; empty means the one `voicecreator
        # setup` creates under the projects folder.
        "qwen": {"python": ""},
        "whisper": {"python": ""},
    },
    "ollama": {"url": "http://localhost:11434", "model": "qwen3.5:9b"},
    "audio": {"target_lufs": -18.0},
    # lines_at_once: how many lines a voicing job hands the engine in one call.
    # Measured on an 8 GB laptop GPU, four at once is about three times faster
    # than one at a time; eight overflows the memory and is slower than one.
    "generation": {"lines_at_once": 4},
    # auto: have Whisper check new clips by itself. Off unless chosen: it only
    # catches clips that are badly broken (garbled, silent, the wrong words),
    # misses some of those, and flags names and stretched words that are fine,
    # so listening is the real check. When on, it waits until no voicing has
    # been asked for for quiet_seconds, so the speech model stays loaded while
    # lines are tried one after another.
    "qa": {"whisper_model": "small", "max_word_error_rate": 0.25, "auto": False, "quiet_seconds": 90},
    "language": "English",
}


def path():
    return db.projects_root() / "settings.json"


def _merge(base: dict, extra: dict) -> dict:
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def load() -> dict:
    data = copy.deepcopy(DEFAULTS)
    try:
        _merge(data, json.loads(path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return data


def save(changes: dict) -> dict:
    data = _merge(load(), changes)
    path().parent.mkdir(parents=True, exist_ok=True)
    path().write_text(json.dumps(data, indent=1), encoding="utf-8")
    return data


def env_dir(env: str):
    return db.projects_root() / "envs" / env


def env_python(env: str) -> str:
    """The interpreter for an engine environment: the configured one, or the managed one."""
    configured = load()["envs"].get(env, {}).get("python")
    if configured:
        return configured
    sub = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    return str(env_dir(env) / sub)
