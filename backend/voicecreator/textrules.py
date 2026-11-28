"""A project's own text rules: how to say particular words, and what not to voice.

* say: wherever the word appears in a line, the engine is given the
  replacement instead ("Ayane" -> "Ah-yah-neh"). The game's text is untouched.
* skip: lines whose whole text matches the pattern (a regular expression, case
  ignored) are not voiced.

Both feed Line.spoken and Line.skip_reason, which are stored, so `apply` must
run after the rules or the lines change. A changed spoken text makes existing
clips out of date, which is what you want after fixing a pronunciation.
"""
import re

from sqlalchemy import update
from sqlmodel import Session, select

from .models import Line, TextRule
from .renpy import text as rpy_text

MANUAL_SKIP = "skipped by hand"
BATCH = 2000


class Rules:
    def __init__(self, s: Session):
        rules = s.exec(select(TextRule).order_by(TextRule.id)).all()
        self.say = [(re.compile(r"(?<!\w)" + re.escape(r.pattern) + r"(?!\w)", re.I), r.replacement or "")
                    for r in rules if r.kind == "say" and r.pattern]
        self.skip = []
        for r in rules:
            if r.kind == "skip" and r.pattern:
                try:
                    self.skip.append((re.compile(r.pattern, re.I), r.pattern))
                except re.error:
                    pass            # a broken pattern is refused when saved; ignore any old one

    def spoken(self, text: str) -> str:
        out = rpy_text.spoken_text(text)
        for pattern, replacement in self.say:
            out = pattern.sub(replacement, out)
        return out

    def skip_reason(self, text: str, manual: bool | None) -> str | None:
        if manual is True:
            return MANUAL_SKIP
        if manual is False:
            return None
        builtin = rpy_text.skip_reason(text)
        if builtin:
            return builtin
        for pattern, source in self.skip:
            if pattern.fullmatch(text):
                return f"matches your skip rule {source}"
        return None


def apply(s: Session) -> int:
    """Recompute spoken text and skip reasons for every line. Returns how many changed. Does not commit."""
    rules = Rules(s)
    changed = []
    for line_id, text, spoken, skip, manual in s.exec(
            select(Line.id, Line.text, Line.spoken, Line.skip_reason, Line.skip_manual)).all():
        new_spoken, new_skip = rules.spoken(text), rules.skip_reason(text, manual)
        if new_spoken != spoken or new_skip != skip:
            changed.append({"id": line_id, "spoken": new_spoken, "skip_reason": new_skip})
    for start in range(0, len(changed), BATCH):
        s.exec(update(Line), params=changed[start:start + BATCH])
    return len(changed)


def validate(kind: str, pattern: str):
    """Raise ValueError with a message for people if the rule can't be used."""
    if kind not in ("say", "skip"):
        raise ValueError("A rule is either 'say' or 'skip'.")
    if not pattern.strip():
        raise ValueError("Write the word or pattern the rule is for.")
    if kind == "skip":
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"That isn't a valid pattern: {exc}")
