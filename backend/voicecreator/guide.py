"""What this machine has been through: the guide's progress, and questions
answered once (going ahead on a machine that will run slowly).

Kept in guide.json beside settings.json and apart from it, because the
Settings form saves settings.json whole and would write back old values.
"""
import json

from . import db

DEFAULTS = {
    "off": False,               # the person skipped the guide
    "learned": [],              # guide steps done once on this machine
    "accepted_slow": False,     # going ahead although the models will spill into system memory
}


def path():
    return db.projects_root() / "guide.json"


def load() -> dict:
    try:
        saved = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def change(off: bool | None = None, learned: list[str] | None = None, forget: bool = False,
           accepted_slow: bool | None = None) -> dict:
    """Update the flags. `learned` adds steps; `forget` clears them, to see the guide again."""
    data = load()
    if off is not None:
        data["off"] = off
    if forget:
        data["learned"] = []
    if learned:
        data["learned"] = sorted(set(data["learned"]) | set(learned))
    if accepted_slow is not None:
        data["accepted_slow"] = accepted_slow
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(target)
    return data
