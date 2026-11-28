"""Turning a script line into text to show and text to speak.

Ported from the experiment's extract.py (tags, skip rules) and generate.py
(`tts_text`). Imported audio is compared against what these functions return,
so a change here makes existing takes out of date. That is correct when the
change is meant, and a bug when it isn't; tests/test_text.py pins the behaviour.
"""
import re

ID_RE = re.compile(r"^(?P<label>.*)_(?P<hash>[0-9a-f]{8})(?:_(?P<dup>\d+))?$")

TAG_RE = re.compile(r"\{/?[^{}]*\}")
# {w} and {p} wait for the player, so the two sides are separate phrases.
PAUSE_TAG_RE = re.compile(r"\s*\{(?:w|p)(?:=[^{}]*)?\}\s*")
EMPHASIS_RE = re.compile(r"\{(i|b)\}(.*?)\{/\1\}")
VARIABLE_RE = re.compile(r"\[[^\[\]]+\]")

HEX_RE = re.compile(r"^(?:[0-9a-f]{2}\s+){3,}[0-9a-f]{2}$", re.I)
# A word fragment such as ".....i?" or "...sei?": leading dots, then <= 3 letters.
FRAGMENT_RE = re.compile(r"^\.{2,}[A-Za-z]{1,3}\?$")

# Ren'Py writes a literal brace or bracket by doubling it.
_BRACE, _BRACKET = "", ""


def _protect(raw: str) -> str:
    return raw.replace("{{", _BRACE).replace("[[", _BRACKET)


def _restore(text: str) -> str:
    return text.replace(_BRACE, "{").replace(_BRACKET, "[")


def label_of(ident: str) -> str:
    """The label a line ID belongs to: everything before the hash."""
    m = ID_RE.match(ident)
    return m.group("label") if m else ident


def display_text(raw: str) -> str:
    """The line with its text tags removed."""
    t = _protect(raw)
    t = PAUSE_TAG_RE.sub(" ", t)
    t = TAG_RE.sub("", t)
    return _restore(t).strip()


def emphasis(raw: str) -> list[str]:
    """Words the script sets in italics or bold."""
    found = (TAG_RE.sub("", m.group(2)).strip() for m in EMPHASIS_RE.finditer(_protect(raw)))
    return [_restore(w) for w in found if w]


def has_tags(raw: str) -> bool:
    return bool(TAG_RE.search(_protect(raw)))


def has_variable(raw: str) -> bool:
    return bool(VARIABLE_RE.search(_protect(raw)))


def skip_reason(text: str) -> str | None:
    """Why a line has nothing to record, or None if it should be voiced."""
    if HEX_RE.match(text):
        return "hex string"
    if not any(c.isalpha() for c in text):
        return "no speakable words"
    if FRAGMENT_RE.match(text):
        return "word fragment"
    return None


def spoken_text(text: str) -> str:
    """What the TTS engine should read for a line's display text."""
    t = text
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = re.sub(r"\.{3,}(?=\w)", "... ", t)      # "death...with" -> "death... with"
    t = re.sub(r"\.{4,}", "...", t)
    t = re.sub(r"-$", ",", t)                   # a line cut off mid-thought
    t = re.sub(r"(?<=\w)-\s", ", ", t)
    return t.strip()
