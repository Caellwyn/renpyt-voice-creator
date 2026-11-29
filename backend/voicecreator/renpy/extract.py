"""Extracting every dialogue line with the game's own engine.

`<bundled python> <launcher>.py . dialogue None`, run from the game root,
writes dialogue.tab there. The IDs in it are the ones auto-voice looks up at
run time, which is why nothing here parses scripts itself. Ren'Py 8 works from
the compiled .rpyc and .rpa files, so the game's source isn't needed.

Older Ren'Py differs in three ways, all met with Doki Doki Literature Club
(Ren'Py 6.99): its Python ships only .pyo files, so it must be started with -O;
its `dialogue` command takes no language argument; and it lists lines only from
.rpy files on disk, so a game shipping compiled scripts exports nothing. For
that last case `rvc_dialogue.py` runs inside the game's Ren'Py and writes the
same rows from every loaded script.
"""
import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

TAB_NAME = "dialogue.tab"
TIMEOUT_SECONDS = 30 * 60
OWN_EXPORT = Path(__file__).with_name("rvc_dialogue.py")
STORY_WALK = Path(__file__).with_name("rvc_flow.py")


class ExtractionError(RuntimeError):
    pass


def python_flags(python: str) -> list[str]:
    """Ren'Py 7 and older ship their Python library as .pyo files only, which
    Python 2 loads only when optimising; their own launchers pass -EO too."""
    return [] if "py3-" in python.replace("\\", "/") else ["-EO"]


def _run(game_path: Path, args: list[str]) -> tuple[int, str]:
    # The app's own virtualenv must not leak into the game's Python.
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP")}
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(args, cwd=str(game_path), env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=TIMEOUT_SECONDS, creationflags=flags)
    except subprocess.TimeoutExpired:
        raise ExtractionError(f"Ren'Py didn't finish within {TIMEOUT_SECONDS // 60} minutes.")
    except OSError as exc:
        raise ExtractionError(f"Couldn't start the game's Python: {exc}")
    return proc.returncode, proc.stdout.decode("utf-8", "replace").strip()


def _count_rows(path: Path) -> int:
    with open(path, encoding="utf-8", errors="replace") as f:
        return max(sum(1 for _ in f) - 1, 0)


def _tail(output: str) -> str:
    return "\n".join(output.splitlines()[-15:]) or "(no output)"


def run_dialogue_export(game_path: Path, python: str, launcher: str, dest: Path) -> str:
    """Put the game's dialogue.tab at `dest`. Returns Ren'Py's output.

    Ren'Py's own export goes first. A dialogue.tab that was already in the game
    folder is left there (refreshed by the run); one that this run created is
    removed again. When the export finds no lines, the app's own export runs.
    """
    tab = game_path / TAB_NAME
    existed = tab.exists()
    before = tab.stat().st_mtime_ns if existed else None
    command = [str(game_path / python), *python_flags(python), str(game_path / launcher), ".", "dialogue"]

    code, output = _run(game_path, [*command, "None"])
    if code != 0 and "unrecognized arguments: None" in output:
        code, output = _run(game_path, command)            # Ren'Py before 7.4: no language argument
    fresh = tab.exists() and tab.stat().st_mtime_ns != before
    rows = _count_rows(tab) if fresh else 0
    if fresh:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tab, dest)
        if not existed:
            tab.unlink()
    if code == 0 and rows:
        return output

    # Nothing exported: an older Ren'Py that only reads .rpy files, or a failure.
    own_code, own_output = _run(game_path, [str(game_path / python), *python_flags(python),
                                            str(OWN_EXPORT), str(game_path / launcher), str(dest)])
    if own_code == 0 and dest.exists() and _count_rows(dest):
        return (f"{output}\n\nRen'Py's own export found {rows} lines, so the app's export ran "
                f"inside the game instead.\n{own_output}").strip()
    raise ExtractionError(
        f"Ren'Py's dialogue export failed (exit code {code}) and found {rows} lines.\n{_tail(output)}\n\n"
        f"The app's own export also failed (exit code {own_code}).\n{_tail(own_output)}")


def run_story_walk(game_path: Path, python: str, launcher: str, dest: Path) -> tuple[list[str] | None, str]:
    """The labels in the order play reaches them from `start` (see rvc_flow.py),
    or None and why not. Only a help for choosing where to start, so a failure
    is reported, never raised."""
    dest.unlink(missing_ok=True)
    try:
        code, output = _run(game_path, [str(game_path / python), *python_flags(python),
                                        str(STORY_WALK), str(game_path / launcher), str(dest)])
    except ExtractionError as exc:
        return None, str(exc)
    if code != 0 or not dest.exists():
        return None, f"exit code {code}\n{_tail(output)}"
    labels = [line.strip() for line in dest.read_text("utf-8", "replace").splitlines() if line.strip()]
    return (labels or None), output


def read_engine_characters(tab: Path) -> dict[str, dict]:
    """Display names and colours the app's own export read from the running game."""
    path = tab.with_name(tab.name + ".characters")
    found = {}
    if not path.exists():
        return found
    for line in path.read_text("utf-8", "replace").splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0]:
            found[parts[0]] = {"display_name": parts[1] or None, "color": parts[2] or None}
    return found


def read_dialogue_tab(path: Path) -> tuple[list[dict], int]:
    """The rows of a dialogue.tab in script order, and how many rows were unreadable."""
    rows, bad = [], 0
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        next(reader, None)                      # header
        for n, row in enumerate(reader):
            if len(row) < 5 or not row[4].strip().isdigit() or not row[0]:
                bad += 1
                continue
            rows.append({"ident": row[0], "who": row[1], "raw": row[2],
                         "file": row[3].replace("\\", "/"), "line_no": int(row[4]), "_n": n})
    # Files in name order, lines in file order; the export's own order breaks ties.
    rows.sort(key=lambda r: (r["file"], r["line_no"], r["_n"]))
    for r in rows:
        del r["_n"]
    return rows, bad
