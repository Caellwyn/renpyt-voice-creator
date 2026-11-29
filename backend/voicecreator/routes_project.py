"""Game updates, text rules, the setup check, and where to start."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlmodel import select

from . import guide, setup, setup_task, state, textrules, updates
from .models import Character, Line, Scene, TextRule
from .web import count, found, open_session

app_router = APIRouter(prefix="/api")
router = APIRouter(prefix="/api/projects/{project_id}")


@app_router.get("/setup/check")
def setup_check():
    data = setup.check()
    return {**data, "report": setup.report(data), "guide": guide.load()}


class SetupBody(BaseModel):
    whisper: bool = False           # set up Whisper too, which only checks clips


@app_router.post("/setup/run")
def setup_run(body: SetupBody | None = None):
    """Build the speech environments and download the models, as `voicecreator setup` does."""
    return setup_task.start_setup(whisper=bool(body and body.whisper))


@app_router.get("/setup/run")
def setup_run_status():
    return setup_task.setup_status()


class PullBody(BaseModel):
    model: str | None = None


@app_router.post("/ollama/pull")
def ollama_pull(body: PullBody):
    """Have Ollama download the director model (by default, the one in Settings)."""
    return setup_task.start_pull(body.model)


@app_router.get("/ollama/pull")
def ollama_pull_status():
    return setup_task.pull_status()


# --- What this machine has learned and chosen ----------------------------------------------

class GuideBody(BaseModel):
    off: bool | None = None
    learned: list[str] | None = None
    forget: bool = False
    accepted_slow: bool | None = None


@app_router.get("/guide")
def get_guide():
    return guide.load()


@app_router.patch("/guide")
def change_guide(body: GuideBody):
    return guide.change(body.off, body.learned, body.forget, body.accepted_slow)


# --- Where to start -----------------------------------------------------------------

# A good first scene is short and has few voices to make: (most speakers, fewest
# lines, most lines). If no scene fits, the next, wider bounds are tried.
EASY = ((3, 15, 60), (4, 8, 120), (10**6, 5, 10**9))
BEGINNING_LINES = 5     # the first scene in play with at least this many lines is where the game begins


@router.get("/scene-suggestions")
def scene_suggestions(project_id: str):
    """Scenes to start with: where the game begins, and a few easy ones (few
    characters, not many lines), earliest in play first when the order of play
    is known. Not under /scenes/, which /scenes/{label} would take."""
    with open_session(project_id) as s:
        rows = s.exec(select(
            Line.label, Line.file, func.count(),
            # Narration needs a voice too, so it counts; "extend" lines continue another's.
            func.count(func.distinct(case((Line.who != "extend", Line.who), else_=None))),
            func.min(Line.order))
            .where(Line.active == True, Line.skip_reason.is_(None))  # noqa: E712
            .group_by(Line.label, Line.file)).all()
        story = dict(s.exec(select(Scene.label, Scene.story_order).where(Scene.story_order.is_not(None))).all())
        scenes = [{"label": label, "file": file, "lines": n, "speaker_count": speakers, "first": first,
                   "story": story.get(label)} for label, file, n, speakers, first in rows]

        beginning = None
        reached = sorted((sc for sc in scenes if sc["story"] is not None and sc["lines"] >= BEGINNING_LINES),
                         key=lambda sc: sc["story"])
        if reached:
            beginning = reached[0]
        elif not story:
            beginning = next((sc for sc in scenes if sc["label"] == "start" and sc["lines"] >= BEGINNING_LINES), None)

        def order(sc):
            if story:       # the earliest easy scenes; ones play never reaches go last
                return (sc["story"] is None, sc["story"] or 0, sc["speaker_count"], sc["first"])
            return (sc["speaker_count"], abs(sc["lines"] - 30), sc["first"])

        easy = []
        for most_speakers, fewest, most in EASY:
            pool = [sc for sc in scenes if sc["speaker_count"] <= most_speakers and fewest <= sc["lines"] <= most
                    and sc is not beginning]
            if pool:
                easy = sorted(pool, key=order)[:5]
                break

        names = {c.who: c.display_name for c in s.exec(select(Character)).all()}
        for sc in ([beginning] if beginning else []) + easy:
            who = s.exec(select(Line.who).where(Line.label == sc["label"], Line.active == True,  # noqa: E712
                                                Line.skip_reason.is_(None), Line.who != "extend")
                         .group_by(Line.who).order_by(func.min(Line.order))).all()
            sc["speakers"] = ["Narration" if w == "" else names.get(w) or w for w in who]
            sc["first_line"] = s.exec(select(Line.text).where(
                Line.label == sc["label"], Line.active == True, Line.skip_reason.is_(None))  # noqa: E712
                .order_by(Line.order).limit(1)).first()
    return {"beginning": beginning, "easy": easy, "story_known": bool(story)}


# --- The guide's view of a project ------------------------------------------------------

PLAYABLE = ("voiced", "flagged", "stale", "approved")


@router.get("/guide")
def project_guide(project_id: str):
    """What the guide needs to know about a project, all counted in SQL: the
    first scene, who in it still needs a voice, which of its voices have no
    reference clip, how much of it is voiced, and whether a line was retaken,
    directed by hand or by the director, and whether anything is installed."""
    from .annotate import HUMAN
    from .models import Annotation, Project, Take, Voice, VoiceVersion
    with open_session(project_id) as s:
        project = s.get(Project, 1)
        directed = dict(s.exec(select(Annotation.source == HUMAN, func.count()).where(
            Annotation.is_current == True, func.trim(func.coalesce(Annotation.direction, "")) != "")  # noqa: E712
            .group_by(Annotation.source == HUMAN)).all())
        out = {"scene": project.first_scene or None, "file": None, "installed": project.installed_at is not None,
               "hand_directions": directed.get(True, 0), "model_directions": directed.get(False, 0)}
        if out["scene"]:
            scene = s.get(Scene, out["scene"])
            out["file"] = scene.file if scene else None
            here = [Line.label == out["scene"], Line.active == True, Line.skip_reason.is_(None)]  # noqa: E712
            names = {c.who: c.display_name for c in s.exec(select(Character)).all()}
            needing = s.exec(select(Line.who).where(*here, Line.voice_id.is_(None), Line.who != "extend")
                             .group_by(Line.who)).all()
            out["needs_voice"] = ["Narration" if w == "" else names.get(w) or w for w in needing]
            used = s.exec(select(Line.voice_id).where(*here, Line.voice_id.is_not(None)).distinct()).all()
            with_clip = set(s.exec(select(VoiceVersion.voice_id).where(
                VoiceVersion.is_current == True, VoiceVersion.voice_id.in_(used))).all())  # noqa: E712
            out["needs_clip"] = [v.name for v in s.exec(select(Voice).where(Voice.id.in_(used))).all()
                                 if v.id not in with_clip]
            out["lines"] = s.exec(select(func.count()).select_from(Line).where(*here)).one()
            out["voiced"] = s.exec(select(func.count()).select_from(Line).where(
                *here, Line.status.in_(PLAYABLE))).one()
            out["retaken"] = s.exec(select(func.count()).select_from(
                select(Take.line_id).join(Line, Line.id == Take.line_id).where(*here)
                .group_by(Take.line_id).having(func.count() > 1).subquery())).one() > 0
    return out


# --- After a game update ---------------------------------------------------------

@router.get("/update/orphans")
def list_orphans(project_id: str):
    with open_session(project_id) as s:
        return {"orphans": updates.orphans(s)}


class CarryBody(BaseModel):
    from_line_id: int
    to_line_id: int


@router.post("/update/carry")
def carry(project_id: str, body: CarryBody):
    with open_session(project_id) as s:
        old, new = found(s.get(Line, body.from_line_id), "line"), found(s.get(Line, body.to_line_id), "line")
        if old.active or not new.active:
            raise HTTPException(400, "Audio is carried from a removed line to one that is in the game.")
        updates.carry_over(s, old.id, new.id)
    return {"ok": True}


class ArchiveBody(BaseModel):
    line_ids: list[int]


@router.post("/update/archive")
def archive(project_id: str, body: ArchiveBody):
    with open_session(project_id) as s:
        n = sum(updates.archive(s, project_id, line_id) for line_id in body.line_ids)
    return {"archived": n, "message": f"Archived {count(n, 'clip')}."}


# --- Text rules --------------------------------------------------------------------

class TextRuleBody(BaseModel):
    kind: str
    pattern: str
    replacement: str | None = None


def _changed(s) -> int:
    """Apply the rules to every line and refresh statuses. Returns how many lines changed."""
    n = textrules.apply(s)
    s.commit()
    if n:
        state.recompute(s)
    return n


@router.get("/text-rules")
def list_text_rules(project_id: str):
    with open_session(project_id) as s:
        rules = s.exec(select(TextRule).order_by(TextRule.kind, TextRule.id)).all()
        return {"rules": [{"id": r.id, "kind": r.kind, "pattern": r.pattern, "replacement": r.replacement}
                          for r in rules]}


@router.post("/text-rules")
def add_text_rule(project_id: str, body: TextRuleBody):
    try:
        textrules.validate(body.kind, body.pattern)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if body.kind == "say" and not (body.replacement or "").strip():
        raise HTTPException(400, "Write how the word should be said.")
    with open_session(project_id) as s:
        s.add(TextRule(kind=body.kind, pattern=body.pattern.strip(),
                       replacement=(body.replacement or "").strip() or None))
        s.flush()
        return {"lines_changed": _changed(s)}


@router.delete("/text-rules/{rule_id}")
def delete_text_rule(project_id: str, rule_id: int):
    with open_session(project_id) as s:
        s.delete(found(s.get(TextRule, rule_id), "rule"))
        s.flush()
        return {"lines_changed": _changed(s)}
