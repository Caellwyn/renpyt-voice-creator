"""Reading character names and colours from a game's source, when it ships any.

This is a convenience, so it only understands the common one-line form:
    define e = Character("Eileen", color="#c8ffc8", ...)
Anything else is left without a display name.
"""
import re
from pathlib import Path

DEFINE_RE = re.compile(
    r"""^\s*define\s+(?P<var>[A-Za-z_]\w*)\s*=\s*(?:Character|DynamicCharacter)\(\s*
        (?:_\(\s*)?(?:None|"(?P<dq>(?:[^"\\]|\\.)*)"|'(?P<sq>(?:[^'\\]|\\.)*)')""",
    re.X)
COLOR_RE = re.compile(r"""(?<![A-Za-z_])(?:who_)?color\s*=\s*["'](?P<color>\#[0-9A-Fa-f]{3,8})["']""")


def read_characters(game_path: Path) -> dict[str, dict]:
    """Map each defined character variable to its display name and colour."""
    found = {}
    for source in sorted((game_path / "game").rglob("*.rpy")):
        try:
            text = source.read_text("utf-8", "replace")
        except OSError:
            continue
        if "Character(" not in text:
            continue
        for line in text.splitlines():
            m = DEFINE_RE.match(line)
            if not m:
                continue
            name = m.group("dq") if m.group("dq") is not None else m.group("sq")
            color = COLOR_RE.search(line)
            found[m.group("var")] = {
                "display_name": name.replace('\\"', '"').replace("\\'", "'") if name else None,
                "color": color.group("color") if color else None,
            }
    return found
