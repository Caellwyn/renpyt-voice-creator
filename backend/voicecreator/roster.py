"""Each character's roster: the voices they may speak with.

A roster is what pickers offer first: Josh's voices, not every voice in the
game. Rules still decide which lines get which voice, and rules never read
the roster. The one promise kept here is that every voice a rule gives a
character is on that character's roster. Every rule written adds its pair
(`add`), opening a project adds any that are missing (`fill`), and a voice
can't come off a roster while a rule still gives it to that character. So
filling on every open never brings back a voice someone took off.
"""
from sqlalchemy import text
from sqlmodel import Session, select

from .models import CastVoice


def add(s: Session, who: str, voice_id: int | None):
    """Put a voice on a character's roster, if it isn't there already."""
    if voice_id is None:            # a rule for "nobody" gives no voice
        return
    s.flush()                       # a voice made in this session must exist first
    s.connection().execute(text("INSERT OR IGNORE INTO castvoice (who, voice_id) VALUES (:who, :voice_id)"),
                           {"who": who, "voice_id": voice_id})


def fill(conn):
    """Add the pairs that rules use and rosters lack. Safe on every open."""
    conn.execute(text("INSERT OR IGNORE INTO castvoice (who, voice_id) "
                      "SELECT DISTINCT who, voice_id FROM voicerule WHERE voice_id IS NOT NULL"))


def by_character(s: Session) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for row in s.exec(select(CastVoice).order_by(CastVoice.voice_id)).all():
        out.setdefault(row.who, []).append(row.voice_id)
    return out


def by_voice(s: Session) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for row in s.exec(select(CastVoice).order_by(CastVoice.who)).all():
        out.setdefault(row.voice_id, []).append(row.who)
    return out
