"""Installing audio into a game, and taking it out again.

Installing copies each line's selected clip to game/voice/<line id>.ogg and
writes one small script that tells Ren'Py's auto-voice to look there. The
game's own scripts are never edited. A manifest records exactly what was put
in, so removing touches nothing else.
"""
import json
import re
import shutil
import zipfile
from pathlib import Path

from sqlmodel import Session, select

from ..models import Line, Take

HOOK_NAME = "rvc_voice_hook.rpy"
MANIFEST_NAME = "rvc_installed.json"

HOOK = '''# Written by Ren'Py Voice Creator. Plays game/voice/<line id>.<ext> for any
# dialogue line that has a matching file; lines without one stay silent.
# Delete this file (and its .rpyc) to turn the voice-over off.

# Runs after the game's own init code, so a game that shipped without voice
# (config.has_voice = False, which silences every voice file) is overruled.
init 999 python:
    def _rvc_auto_voice(ident):
        for ext in ("ogg", "mp3", "wav"):
            fn = "voice/%s.%s" % (ident, ext)
            if renpy.loadable(fn):
                return fn
        return None

    config.has_voice = True
    config.auto_voice = _rvc_auto_voice
'''

AUTO_VOICE_RE = re.compile(r"^\s*(?:define\s+)?config\.auto_voice\s*=", re.M)
VOICE_STMT_RE = re.compile(r"^\s*voice\s+[\"'\w]", re.M)


def selected_clips(s: Session) -> list[tuple[str, str]]:
    """(line ID, clip path relative to the project) for every line that has audio to install."""
    rows = s.exec(select(Line.ident, Take.file).join(Take, Take.line_id == Line.id).where(
        Take.status == "selected", Line.active == True, Line.skip_reason.is_(None))  # noqa: E712
        .order_by(Line.order)).all()
    return [(ident, file) for ident, file in rows]


def read_manifest(game: Path) -> list[str]:
    try:
        return json.loads((game / "game" / "voice" / MANIFEST_NAME).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        return []


def conflicts(game: Path) -> list[str]:
    """Things in the game's own scripts that would fight with the hook."""
    auto, voiced = [], 0
    for source in (game / "game").rglob("*.rpy"):
        if source.name == HOOK_NAME:
            continue
        try:
            text = source.read_text("utf-8", "replace")
        except OSError:
            continue
        if AUTO_VOICE_RE.search(text):
            auto.append(source.relative_to(game).as_posix())
        voiced += len(VOICE_STMT_RE.findall(text))
    out = []
    if auto:
        out.append("config.auto_voice is also set in " + ", ".join(sorted(auto))
                   + ". The app's hook runs after it and replaces it, so the game's own auto-voice files won't play.")
    if voiced:
        out.append(f"The game has {voiced:,} voice statements of its own. "
                   "Those lines will keep their original audio.")
    return out


def status(s: Session, game: Path, project_dir: Path) -> dict:
    clips = selected_clips(s)
    size = sum((project_dir / f).stat().st_size for _, f in clips if (project_dir / f).is_file())
    installed = read_manifest(game)
    return {"ready": len(clips), "size_bytes": size, "installed": len(installed),
            "hook_installed": (game / "game" / HOOK_NAME).is_file(),
            "warnings": conflicts(game) if (game / "game").is_dir() else ["The game folder is missing."]}


def install(s: Session, game: Path, project_dir: Path, report) -> int:
    voice_dir = game / "game" / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)
    clips = selected_clips(s)
    names = set()
    for n, (ident, file) in enumerate(clips, 1):
        src = project_dir / file
        if not src.is_file():
            continue
        shutil.copyfile(src, voice_dir / f"{ident}.ogg")
        names.add(f"{ident}.ogg")
        if n % 200 == 0:
            report.step(n, len(clips), f"Copied {n:,} of {len(clips):,} clips.")
    # Clips this app installed earlier for lines that no longer have audio.
    for old in set(read_manifest(game)) - names:
        (voice_dir / old).unlink(missing_ok=True)
    (voice_dir / MANIFEST_NAME).write_text(json.dumps({"files": sorted(names)}), encoding="utf-8")
    (game / "game" / HOOK_NAME).write_text(HOOK, encoding="utf-8")
    return len(names)


def uninstall(game: Path) -> int:
    voice_dir = game / "game" / "voice"
    files = read_manifest(game)
    for name in files:
        (voice_dir / name).unlink(missing_ok=True)
    (voice_dir / MANIFEST_NAME).unlink(missing_ok=True)
    for name in (HOOK_NAME, HOOK_NAME + "c"):
        (game / "game" / name).unlink(missing_ok=True)
    try:
        voice_dir.rmdir()               # only if nothing else lives there
    except OSError:
        pass
    return len(files)


PACK_README_NAME = "VOICE_PACK_README.txt"
PACK_README = """Voice pack for {game}

Installing
  Unzip this into the game's main folder: the one that contains the "game"
  folder and the program you start the game with. Do not unzip it into the
  "game" folder itself, or the game won't find the voices.
  Then start the game. Lines that have a recording are spoken.

What it adds
  game/{hook}   tells the game where the voices are
  game/voice/              one sound file per spoken line
  {readme}    this file

Removing
  Delete game/{hook}, game/{hook}c and the game/voice folder.

The voices only match the version of the game they were made for. A line that
was reworded in another version is simply silent.

Made with Ren'Py Voice Creator.
"""


def export_pack(s: Session, project_dir: Path, dest: Path, report, game_name: str = "this game") -> int:
    """A zip to unpack into another copy of the game: game/voice/, the hook, and a readme."""
    clips = selected_clips(s)
    dest.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    # The clips are already compressed, so they are stored as they are.
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_STORED) as z:
        z.writestr(PACK_README_NAME, PACK_README.format(game=game_name, hook=HOOK_NAME, readme=PACK_README_NAME))
        z.writestr(f"game/{HOOK_NAME}", HOOK)
        for n, (ident, file) in enumerate(clips, 1):
            src = project_dir / file
            if src.is_file():
                z.write(src, f"game/voice/{ident}.ogg")
                count += 1
            if n % 500 == 0:
                report.step(n, len(clips), f"Packed {n:,} of {len(clips):,} clips.")
    return count
