"""Changes to many lines at once, chosen on the Script tab with shift and control.

A voice chosen for a selection becomes line-range rules, the same kind the
line panel makes for one line. Rules for narrower ranges win, so the ranges a
speaker has in a file are rebuilt together rather than stacked on each other.
"""
from bisect import bisect_left, bisect_right

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import Session, select

from . import db, roster, state, textrules
from .linequery import ACTIVE, LineFilter
from .models import Line, Take, Voice, VoiceRule
from .web import open_session

router = APIRouter(prefix="/api/projects/{project_id}")

MOST = 5000          # lines one selection can hold
ACTIONS = ("voice", "approve", "unapprove", "reject", "skip", "unskip", "clear_takes")


def _filter(file: str | None = None, label: str | None = None,
            status: list[str] | None = Query(None), who: str | None = None,
            voice: str | None = None, q: str | None = None) -> LineFilter:
    return LineFilter(file=file, label=label, status=status, who=who, voice=voice, q=q)


@router.get("/line-ids")
def line_ids(project_id: str, flt: LineFilter = Depends(_filter), offset: int = 0, limit: int = Query(MOST, le=MOST)):
    """The IDs of the lines matching a filter, in script order: what shift-click
    and "select all" need, including rows that aren't loaded yet."""
    cond = flt.conditions()
    with open_session(project_id) as s:
        total = s.exec(select(func.count()).select_from(Line).where(*cond)).one()
        ids = s.exec(select(Line.id).where(*cond).order_by(Line.order).offset(offset).limit(limit)).all()
        return {"total": total, "ids": list(ids)}


class LineIdsBody(BaseModel):
    line_ids: list[int]


@router.post("/lines/speakers")
def speakers_of(project_id: str, body: LineIdsBody):
    """Who speaks the chosen lines, so a voice picker can offer their voices first."""
    if len(body.line_ids) > MOST:
        raise HTTPException(400, f"Choose at most {MOST:,} lines at a time.")
    with open_session(project_id) as s:
        who = s.exec(select(Line.who).where(Line.id.in_(body.line_ids)).distinct().order_by(Line.who)).all()
    return {"who": list(who)}


class BulkBody(BaseModel):
    line_ids: list[int]
    action: str
    voice: str | None = None        # for "voice": a voice ID, "nobody" (silent), or "cast" (undo line choices)
    thought: bool | None = None     # for "voice": narration is the voice's inner thought; None keeps each line's.
    #                                 Lines with a speaker always keep theirs.


def _rebuild_ranges(s: Session, who: str, file: str, choose: dict[int, tuple[int | None, bool] | None]):
    """Apply per-line choices to one speaker's line-range rules in one file.
    `choose` maps a line number to (voice, thought), or to None to let the
    wider rules decide again."""
    rules = sorted(s.exec(select(VoiceRule).where(
        VoiceRule.who == who, VoiceRule.file == file, VoiceRule.scope == "lines")).all(), key=state._rule_order)
    numbers = list(s.exec(select(Line.line_no).where(ACTIVE, Line.who == who, Line.file == file)
                          .distinct().order_by(Line.line_no)).all())
    # What each line gets now, narrowest rule last so it wins, as in state.apply_rules.
    want: dict[int, tuple[int | None, bool]] = {}
    for r in rules:
        for n in numbers[bisect_left(numbers, r.first_line):bisect_right(numbers, r.last_line)]:
            want[n] = (r.voice_id, r.thought)
    for n, choice in choose.items():
        if choice is None:
            want.pop(n, None)
        else:
            want[n] = choice
    # Runs of neighbouring lines (of this speaker) that get the same voice.
    runs: list[tuple[int, int, tuple]] = []
    joined = False      # the previous line of this speaker belongs to the last run
    for n in numbers:
        if n not in want:
            joined = False
            continue
        if joined and runs[-1][2] == want[n]:
            runs[-1] = (runs[-1][0], n, want[n])
        else:
            runs.append((n, n, want[n]))
        joined = True
    # Keep a rule that already says the same thing, so its note and place survive.
    old = {(r.first_line, r.last_line, (r.voice_id, r.thought)): r for r in rules}
    keep = set()
    for first, last, (voice_id, thought) in runs:
        rule = old.get((first, last, (voice_id, thought)))
        if rule is None:
            rule = VoiceRule(who=who, scope="lines", file=file, first_line=first, last_line=last,
                             voice_id=voice_id, thought=thought)
            s.add(rule)
            roster.add(s, who, voice_id)
        keep.add(id(rule))
    for r in rules:
        if id(r) not in keep:
            s.delete(r)


def _set_voice(s: Session, lines: list[Line], voice: str, thought: bool | None) -> int:
    if voice == "cast":
        voice_id = None
    elif voice == "nobody":
        voice_id = None
    else:
        try:
            voice_id = int(voice)
        except ValueError:
            raise HTTPException(400, "Choose a voice.")
        if s.get(Voice, voice_id) is None:
            raise HTTPException(400, "That voice doesn't exist.")
    groups: dict[tuple[str, str], dict] = {}
    for line in lines:
        keep = thought is None or line.who != ""      # only narration can be a thought
        choice = None if voice == "cast" else (voice_id, line.thought if keep else thought)
        groups.setdefault((line.who, line.file), {})[line.line_no] = choice
    for (who, file), choose in groups.items():
        _rebuild_ranges(s, who, file, choose)
    s.commit()
    state.recompute(s)
    return len(lines)


@router.post("/lines/bulk")
def bulk(project_id: str, body: BulkBody):
    """Do one thing to many lines. Says how many changed and why any were left alone."""
    if body.action not in ACTIONS:
        raise HTTPException(400, "Unknown action.")
    if not body.line_ids:
        raise HTTPException(400, "Select some lines first.")
    if len(body.line_ids) > MOST:
        raise HTTPException(400, f"A selection can hold up to {MOST:,} lines.")
    with open_session(project_id) as s:
        lines = list(s.exec(select(Line).where(Line.id.in_(body.line_ids), ACTIVE)).all())
        ids = [l.id for l in lines]
        left: dict[str, int] = {}

        if body.action == "voice":
            if body.voice is None:
                raise HTTPException(400, "Choose a voice.")
            return {"changed": _set_voice(s, lines, body.voice, body.thought), "left_alone": {}}

        if body.action in ("skip", "unskip"):
            changed = 0
            for line in lines:
                if body.action == "skip" and line.skip_reason is None:
                    line.skip_manual, line.skip_reason = True, textrules.MANUAL_SKIP
                elif body.action == "unskip" and line.skip_reason == textrules.MANUAL_SKIP:
                    line.skip_manual, line.skip_reason = False, None
                elif body.action == "unskip" and line.skip_reason:
                    left["skipped by a rule in Pronunciation and skipping"] = left.get(
                        "skipped by a rule in Pronunciation and skipping", 0) + 1
                    continue
                else:
                    continue
                s.add(line)
                changed += 1
            s.commit()
            state.recompute_lines(s, ids)
            return {"changed": changed, "left_alone": left}

        takes = list(s.exec(select(Take).where(Take.line_id.in_(ids))).all())
        if body.action == "clear_takes":
            unused = [t for t in takes if t.status != "selected"]
            for t in unused:
                (db.project_dir(project_id) / t.file).unlink(missing_ok=True)
                s.delete(t)
            s.commit()
            state.recompute_lines(s, list({t.line_id for t in unused}))
            return {"changed": len(unused), "left_alone": {}}

        in_use = {t.line_id: t for t in takes if t.status == "selected"}
        no_clip = len([i for i in ids if i not in in_use])
        if no_clip:
            left["have no clip"] = no_clip
        changed = 0
        for take in in_use.values():
            if body.action == "approve" and not take.approved:
                take.approved = True
            elif body.action == "unapprove" and take.approved:
                take.approved = False
            elif body.action == "reject":
                if take.approved:
                    left["are approved (unlock them first)"] = left.get("are approved (unlock them first)", 0) + 1
                    continue
                take.status = "rejected"
            else:
                continue
            s.add(take)
            changed += 1
        s.commit()
        state.recompute_lines(s, list(in_use))
        return {"changed": changed, "left_alone": left}
