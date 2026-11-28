"""Finding what is needed to run a game's own Ren'Py: its launcher script,
its bundled Python and its engine version."""
import re
import sys
from pathlib import Path

# Ren'Py 8 keeps Python under lib/py3-<platform>; Ren'Py 7 under lib/<platform>.
if sys.platform == "win32":
    PYTHON_GLOBS = ["lib/py3-windows-*/python.exe", "lib/py2-windows-*/python.exe", "lib/windows-*/python.exe"]
elif sys.platform == "darwin":
    PYTHON_GLOBS = ["lib/py3-mac-*/python", "lib/py2-mac-*/python", "lib/mac-*/python", "lib/darwin-*/python"]
else:
    PYTHON_GLOBS = ["lib/py3-linux-*/python", "lib/py2-linux-*/python", "lib/linux-*/python"]


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def find_launcher(root: Path) -> Path | None:
    scripts = sorted(p for p in root.glob("*.py") if p.is_file())
    # A distributed game ships <name>.py beside <name>.exe and <name>.sh.
    paired = [p for p in scripts if p.with_suffix(".exe").exists() or p.with_suffix(".sh").exists()]
    for group in (paired, scripts):
        if group:
            return group[0]
    return None


def find_python(root: Path) -> Path | None:
    for pattern in PYTHON_GLOBS:
        found = sorted(p for p in root.glob(pattern) if p.is_file())
        # Prefer 64-bit when both are shipped.
        found.sort(key=lambda p: "x86_64" not in p.parent.name)
        if found:
            return found[0]
    return None


def find_version(root: Path) -> str | None:
    vc = root / "renpy" / "vc_version.py"
    if vc.is_file():
        m = re.search(r"^version\s*=\s*u?['\"]([\d.]+)['\"]", vc.read_text("utf-8", "replace"), re.M)
        if m:
            return m.group(1)
    init = root / "renpy" / "__init__.py"
    if init.is_file():
        m = re.search(r"version_tuple\s*=\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", init.read_text("utf-8", "replace"))
        if m:
            return ".".join(m.groups())
    return None


def detect(game_path: str) -> dict:
    """Describe a game folder. `problems` is empty when extraction can run."""
    root = Path(game_path.strip().strip('"'))
    out = {"game_path": str(root), "name": root.name, "launcher": None, "python": None,
           "renpy_version": None, "has_source": False, "problems": []}
    if not root.is_dir():
        out["problems"].append("That folder doesn't exist.")
        return out
    if not (root / "game").is_dir() or not (root / "renpy").is_dir():
        out["problems"].append("This isn't a Ren'Py game folder: it should contain 'game' and 'renpy' folders.")
        return out
    launcher, python = find_launcher(root), find_python(root)
    out["renpy_version"] = find_version(root)
    out["has_source"] = any((root / "game").glob("*.rpy"))
    if launcher:
        out["launcher"] = _rel(launcher, root)
    else:
        out["problems"].append("No launcher script (<name>.py) was found in the folder.")
    if python:
        out["python"] = _rel(python, root)
    else:
        out["problems"].append("The game's bundled Python wasn't found under 'lib'.")
    return out
