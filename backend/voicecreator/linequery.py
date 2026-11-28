"""Choosing lines: the same filters whether you are browsing them or acting on them."""
from pydantic import BaseModel

from .models import Line

ACTIVE = Line.active == True  # noqa: E712


class LineFilter(BaseModel):
    file: str | None = None
    label: str | None = None
    status: list[str] | None = None
    who: str | None = None          # "" is narration; None is everyone
    voice: str | None = None        # a voice ID, or "none"
    q: str | None = None
    line_ids: list[int] | None = None

    def conditions(self) -> list:
        cond = [ACTIVE]
        if self.line_ids is not None:
            cond.append(Line.id.in_(self.line_ids))
        if self.file:
            cond.append(Line.file == self.file)
        if self.label:
            cond.append(Line.label == self.label)
        if self.status:
            cond.append(Line.status.in_(self.status))
        if self.who is not None:
            cond.append(Line.who == self.who)
        if self.voice == "none":
            cond.append(Line.voice_id.is_(None))
        elif self.voice:
            cond.append(Line.voice_id == int(self.voice))
        if self.q:
            cond.append(Line.text.contains(self.q, autoescape=True))
        return cond

    def describe(self, n: int) -> str:
        """A short name for n lines of this selection, for job titles."""
        lines = f"{n:,} line{'s' if n != 1 else ''}"
        if self.line_ids is not None:
            return lines
        where = self.label or (self.file or "").removeprefix("game/")
        return f"{lines} in {where}" if where else lines
