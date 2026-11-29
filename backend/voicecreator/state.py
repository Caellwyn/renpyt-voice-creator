"""Which voice speaks each line, and whether its audio is still good.

Two rules live here and nowhere else:

* Voice rules. A rule gives a character's lines to a voice within a scope;
  the most specific scope wins (lines, then label, then file, then global).
* Status. Skipped, then approved, then out of date, then flagged by a check,
  then voiced: the first that applies.
* Out of date. A selected take is stale when what it was made from differs
  from what the line would be voiced with now: the spoken text, the voice's
  current version, and (only for a take whose engine follows directions) the
  instruction the engine heard. Which engine the project uses doesn't count:
  switching engines changes how new takes are made, and a take keeps whichever
  engine made it.

`recompute` writes the results to Line.voice_id, Line.thought and Line.status.
"""
import hashlib
import json

from sqlalchemy import case, update
from sqlmodel import Session, select

from .engines.registry import ENGINES, uses_instructions
from .models import Annotation, Line, Take, Voice, VoiceRule, VoiceVersion

# Raised when the rule for out of date changes, so that projects saved under
# the old rule are put right when they are opened (db.engine_for).
STATE_VERSION = 1

SCOPES = ("global", "file", "label", "lines")
STATUSES = ("unvoiced", "voiced", "stale", "flagged", "approved", "skipped")


def annotation_hash(emotion, pace, direction, emphasis) -> str:
    payload = json.dumps([emotion or "", pace or "", direction or "", list(emphasis or [])],
                         ensure_ascii=False)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def effective_spoken(line: Line) -> str:
    return line.spoken_override or line.spoken


def _rule_order(rule: VoiceRule):
    """Least specific first, so that later updates overwrite earlier ones."""
    span = 0
    if rule.scope == "lines":
        span = -((rule.last_line or 0) - (rule.first_line or 0))    # narrower ranges last
    return (SCOPES.index(rule.scope) if rule.scope in SCOPES else 0, span, rule.id or 0)


def _rule_condition(rule: VoiceRule):
    cond = [Line.who == rule.who]
    if rule.scope == "file":
        cond.append(Line.file == rule.file)
    elif rule.scope == "label":
        cond.append(Line.label == rule.label)
    elif rule.scope == "lines":
        cond += [Line.file == rule.file, Line.line_no >= rule.first_line, Line.line_no <= rule.last_line]
    return cond


def apply_rules(session: Session):
    session.exec(update(Line).values(voice_id=None, thought=False))
    for rule in sorted(session.exec(select(VoiceRule)).all(), key=_rule_order):
        session.exec(update(Line).where(*_rule_condition(rule))
                     .values(voice_id=rule.voice_id, thought=rule.thought))


class Inputs:
    """The current inputs that takes are compared against. `every_line` loads
    every line's direction at once, for a pass over the whole project; without
    it each line's is looked up when asked for."""

    def __init__(self, session: Session, every_line: bool = False):
        self.voices = {v.id: v for v in session.exec(select(Voice)).all()}
        self.versions = {v.id: v for v in session.exec(select(VoiceVersion)).all()}
        self.current = {v.voice_id: v for v in self.versions.values() if v.is_current}
        self._session = session
        self._instructions = None
        if every_line:
            self._instructions = {a.line_id: instruction_for(a) for a in session.exec(
                select(Annotation).where(Annotation.is_current == True)).all()}  # noqa: E712

    def version_label(self, version_id) -> str:
        v = self.versions.get(version_id)
        if v is None:
            return "an unknown voice version"
        return f"{self.voices[v.voice_id].name} v{v.number}"

    def instruction(self, line_id) -> str | None:
        """What an engine that follows directions would be told for this line now."""
        if self._instructions is not None:
            return self._instructions.get(line_id)
        return instruction_for(current_annotation(self._session, line_id))


def stale_reasons(line: Line, take: Take, inputs: Inputs) -> list[dict]:
    """Why a take no longer matches its line. Empty when it is up to date."""
    reasons = []
    spoken = effective_spoken(line)
    if take.text_sent != spoken:
        reasons.append({"kind": "text",
                        "detail": f"The text has changed. It was recorded as “{take.text_sent}”."})

    made_with = inputs.versions.get(take.voice_version_id)
    current = inputs.current.get(line.voice_id)
    if line.voice_id is None:
        reasons.append({"kind": "voice", "detail": "No voice is assigned to this line now."})
    elif made_with is None:
        reasons.append({"kind": "voice", "detail": "The voice version this was made with isn't recorded."})
    elif made_with.voice_id != line.voice_id:
        reasons.append({"kind": "voice",
                        "detail": f"Made with {inputs.version_label(made_with.id)}, but the line now "
                                  f"belongs to {inputs.voices[line.voice_id].name}."})
    elif current is None or current.id != made_with.id:
        now = f"v{current.number}" if current else "not set"
        reasons.append({"kind": "voice",
                        "detail": f"Made with {inputs.version_label(made_with.id)}; "
                                  f"the current version is {now}."})

    if take.engine not in ENGINES:
        reasons.append({"kind": "engine",
                        "detail": f"Made with {take.engine}, an engine this version of the app doesn't have."})
    elif uses_instructions(take.engine) and (take.instruction_sent or None) != inputs.instruction(line.id):
        # Compared as the engine heard it, pace included. Emotion and emphasis
        # aren't sent, so changing only those doesn't call for a new clip.
        reasons.append({"kind": "annotation", "detail": "The direction has changed since this was made."})
    return reasons


def take_status(line: Line, take: Take, inputs: Inputs) -> str:
    if line.skip_reason:
        return "skipped"
    # A person listened and accepted it, whatever the checks said and whatever
    # changed since: voicing picks lines by status, so an approved clip that
    # showed as out of date would be replaced. Its panel still says what changed.
    if take.approved:
        return "approved"
    if stale_reasons(line, take, inputs):
        return "stale"
    return "flagged" if take.qa_flags not in ("[]", "", None) else "voiced"


PACES = ("slow", "normal", "fast")


def compose_instruction(direction: str | None, pace: str | None) -> str | None:
    """What an engine that follows directions is told: the direction, and the
    pace when it isn't normal. Nothing at all when there is no direction."""
    if not (direction or "").strip():
        return None
    text = direction.strip()
    if pace in ("slow", "fast"):
        text += f" Speak at a {pace} pace."
    return text


def split_instruction(instruction: str) -> tuple[str, str]:
    """The direction and pace an instruction was composed from."""
    for pace in ("slow", "fast"):
        tail = f" Speak at a {pace} pace."
        if instruction.endswith(tail):
            return instruction[:-len(tail)], pace
    return instruction, "normal"


def instruction_for(annotation: Annotation | None) -> str | None:
    """The instruction an engine is given for a line, from its direction."""
    if annotation is None:
        return None
    return compose_instruction(annotation.direction, annotation.pace)


def take_differs(line: Line, take: Take, inputs: Inputs) -> dict:
    """How a take differs from what the line would be voiced with now: its
    words, and its direction (only for an engine that follows directions)."""
    return {"words": take.text_sent != effective_spoken(line),
            "direction": uses_instructions(take.engine)
            and (take.instruction_sent or None) != inputs.instruction(line.id)}


def current_annotation(session: Session, line_id: int) -> Annotation | None:
    return session.exec(select(Annotation).where(
        Annotation.line_id == line_id, Annotation.is_current == True)).first()  # noqa: E712


def recompute_lines(session: Session, line_ids: list[int]):
    """Refresh the status of a few lines after their takes or annotations
    changed. Voice rules are untouched, so resolved voices stay as they are. Commits."""
    inputs = Inputs(session)
    for line_id in line_ids:
        line = session.get(Line, line_id)
        if line is None:
            continue
        take = session.exec(select(Take).where(Take.line_id == line_id, Take.status == "selected")).first()
        if take is not None:
            line.status = take_status(line, take, inputs)
        else:
            line.status = "skipped" if line.skip_reason else "unvoiced"
        session.add(line)
    session.commit()


def recompute(session: Session):
    """Refresh every line's resolved voice and status. Commits."""
    apply_rules(session)
    session.exec(update(Line).values(
        status=case((Line.skip_reason.is_not(None), "skipped"), else_="unvoiced")))
    inputs = Inputs(session, every_line=True)
    selected = session.exec(select(Take, Line).join(Line, Line.id == Take.line_id)
                            .where(Take.status == "selected")).all()
    by_status = {}
    for take, line in selected:
        by_status.setdefault(take_status(line, take, inputs), []).append(line.id)
    for status, ids in by_status.items():
        for start in range(0, len(ids), 500):
            session.exec(update(Line).where(Line.id.in_(ids[start:start + 500])).values(status=status))
    session.commit()
