"""After a game update: audio whose line is gone.

Line IDs are hashes of the text, so editing a line gives it a new ID and
leaves its audio attached to an ID the game no longer has. For each such
orphan this looks for the line that most likely replaced it (the same file and
label, similar words, no audio of its own) and offers to carry the audio over.
Nothing moves until the user says so, and audio that isn't carried over is
archived rather than deleted.
"""
import shutil
from difflib import SequenceMatcher

from sqlmodel import Session, select

from . import db, state
from .models import Annotation, Line, Take

MIN_SIMILARITY = 0.55


def orphans(s: Session) -> list[dict]:
    """Removed lines that still hold audio, each with its best replacement, if any."""
    gone = s.exec(select(Line).where(Line.active == False, Line.id.in_(  # noqa: E712
        select(Take.line_id).where(Take.status.in_(("selected", "candidate"))))).order_by(Line.order)).all()
    out, taken = [], set()
    for old in gone:
        with_audio = select(Take.line_id).where(Take.status == "selected")
        candidates = s.exec(select(Line).where(
            Line.active == True, Line.file == old.file, Line.label == old.label,  # noqa: E712
            Line.who == old.who, Line.id.not_in(with_audio))).all()
        best, score = None, 0.0
        for cand in candidates:
            if cand.id in taken:
                continue
            ratio = SequenceMatcher(None, old.text.lower(), cand.text.lower()).ratio()
            if ratio > score:
                best, score = cand, ratio
        if best is not None and score >= MIN_SIMILARITY:
            taken.add(best.id)
        else:
            best = None
        out.append({
            "line_id": old.id, "ident": old.ident, "file": old.file, "label": old.label, "who": old.who,
            "text": old.text,
            "takes": len(s.exec(select(Take.id).where(
                Take.line_id == old.id, Take.status.in_(("selected", "candidate")))).all()),
            "match": None if best is None else {
                "line_id": best.id, "text": best.text, "line_no": best.line_no,
                "similarity": round(score, 2), "same_words": state.effective_spoken(best) == state.effective_spoken(old)},
        })
    return out


def carry_over(s: Session, from_id: int, to_id: int):
    """Give a removed line's audio, directions and wording to the line that replaced it."""
    old, new = s.get(Line, from_id), s.get(Line, to_id)
    for take in s.exec(select(Take).where(Take.line_id == old.id)).all():
        take.line_id = new.id
        s.add(take)
    has_direction = s.exec(select(Annotation).where(Annotation.line_id == new.id)).first() is not None
    for ann in s.exec(select(Annotation).where(Annotation.line_id == old.id)).all():
        ann.line_id = new.id
        if has_direction:
            ann.is_current = False
        s.add(ann)
    s.commit()
    # If the words changed, the clip now shows as out of date, which is the truth.
    state.recompute_lines(s, [new.id])


def archive(s: Session, project_id: str, line_id: int) -> int:
    """Set a removed line's audio aside in the project's archive folder."""
    folder = db.project_dir(project_id)
    n = 0
    for take in s.exec(select(Take).where(Take.line_id == line_id,
                                          Take.status.in_(("selected", "candidate")))).all():
        src = folder / take.file
        rel = "archive/" + take.file
        if src.is_file():
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), folder / rel)
            take.file = rel
        take.status, take.approved = "archived", False
        s.add(take)
        n += 1
    s.commit()
    return n
