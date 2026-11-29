"""Jobs, generation, takes, installing, settings and live events."""
import asyncio
import json
import os
import queue
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import case, func, or_
from sqlmodel import select

from . import annotate, db, generation, gpu, jobs, qa, settings, state
from .engines.registry import ENGINES, uses_instructions
from .linequery import LineFilter
from .models import Annotation, CastVoice, Job, Line, Project, Scene, Take, Voice, VoiceCandidate, VoiceVersion, now
from .renpy import hook
from .web import count, found, open_session

app_router = APIRouter(prefix="/api")
router = APIRouter(prefix="/api/projects/{project_id}")

# Which lines "generate" picks out of a selection.
WHICH = {
    "todo": ("unvoiced", "stale"),          # everything that needs audio
    "flagged": ("flagged",),
    "unvoiced": ("unvoiced",),
    "stale": ("stale",),
    "all": ("unvoiced", "stale", "voiced", "flagged"),  # redo, except approved lines
}


# --- Settings and machine status ----------------------------------------------

@app_router.get("/settings")
def get_settings():
    data = settings.load()
    return {"settings": data, "path": str(settings.path()),
            "envs": {env: {"python": settings.env_python(env),
                           "found": Path(settings.env_python(env)).is_file()} for env in data["envs"]},
            "engines": {k: {"label": v["label"], "summary": v["summary"], "env": v["env"],
                            "capabilities": sorted(v["capabilities"])} for k, v in ENGINES.items()}}


@app_router.put("/settings")
def put_settings(changes: dict):
    settings.save(changes)
    return get_settings()


@app_router.get("/gpu")
def gpu_status():
    return gpu.status()


@app_router.get("/ollama/models")
def ollama_models():
    """The models Ollama has, for choosing the director model."""
    try:
        return {"models": gpu.ollama_models(), "error": None}
    except Exception:
        return {"models": [], "error": "Ollama isn't answering at that address. Is it running?"}


PICK_FOLDER = """
import sys, tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
root.update()
sys.stdout.reconfigure(encoding="utf-8")
print(filedialog.askdirectory(parent=root, title=sys.argv[1], mustexist=True, initialdir=sys.argv[2] or None))
"""


class PickBody(BaseModel):
    title: str = "Choose the game's folder"
    start: str = ""


@app_router.post("/pick-folder")
def pick_folder(body: PickBody):
    """Open the system's folder chooser on this computer and return what was
    picked. A web page isn't told the real path of a folder, so the app, which
    runs on the same machine, asks instead."""
    start = body.start if body.start and Path(body.start).is_dir() else ""
    try:
        done = subprocess.run([sys.executable, "-c", PICK_FOLDER, body.title, start], capture_output=True,
                              encoding="utf-8", timeout=900, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        return {"path": None}
    if done.returncode != 0:
        raise HTTPException(500, "The folder chooser couldn't be opened. Paste the path instead.")
    picked = done.stdout.strip()
    return {"path": str(Path(picked)) if picked else None}


# --- Jobs ------------------------------------------------------------------------

@router.get("/jobs")
def list_jobs(project_id: str, limit: int = 30):
    with open_session(project_id) as s:
        rows = s.exec(select(Job).order_by(Job.id.desc()).limit(limit)).all()
        return {"jobs": [jobs.job_json(j) for j in rows]}


@router.get("/jobs/{job_id}")
def get_job(project_id: str, job_id: int):
    with open_session(project_id) as s:
        return jobs.job_json(found(s.get(Job, job_id), "job"), log=True)


@router.post("/jobs/{job_id}/{action}")
def control_job(project_id: str, job_id: int, action: str):
    if action not in ("pause", "resume", "cancel"):
        raise HTTPException(404, "Not found.")
    with open_session(project_id):
        pass
    try:
        return jobs.job_json(jobs.control(project_id, job_id, action))
    except KeyError:
        raise HTTPException(404, "No such job.")


@router.get("/events")
async def events(project_id: str):
    """Server-sent events: job progress and lines whose audio or status changed."""
    with open_session(project_id):
        pass
    q = jobs.subscribe(project_id)

    async def stream():
        try:
            yield ": connected\n\n"
            while True:
                try:
                    event = await asyncio.to_thread(q.get, True, 15)
                    yield f"data: {json.dumps(event)}\n\n"
                except queue.Empty:
                    yield ": keep-alive\n\n"
        finally:
            jobs.unsubscribe(project_id, q)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --- Generation ------------------------------------------------------------------

class GenerateBody(BaseModel):
    filter: LineFilter
    which: str = "todo"
    engine: str | None = None
    dry_run: bool = False
    # False for a line voiced by hand from its panel: the person is about to
    # listen to it, so Whisper needn't.
    check: bool = True
    # Also redo lines that have a direction their clip ignores (see below).
    include_ignoring: bool = False


def pace_for(lines_at_once: int) -> float:
    """How long voicing takes for each second of audio it makes, by how many
    lines go to the engine in one call. Measured on an 8 GB laptop GPU with the
    directable engine: one at a time about 3x the audio's length, two about
    1.85x, four or more about 1.2x."""
    return {1: 3.0, 2: 1.85, 3: 1.5}.get(int(lines_at_once), 1.2)


def ignoring_direction(s, conditions: list) -> list[int]:
    """Lines whose clip was made by an engine that ignores directions, though
    the line has a direction now. Such a clip isn't out of date (a clip keeps
    whichever engine made it), so "what's missing" leaves it alone unless asked."""
    steady = [k for k in ENGINES if not uses_instructions(k)]
    return list(s.exec(
        select(Line.id)
        .join(Take, (Take.line_id == Line.id) & (Take.status == "selected"))
        .join(Annotation, (Annotation.line_id == Line.id) & (Annotation.is_current == True))  # noqa: E712
        .where(*conditions, Line.status.in_(("voiced", "flagged")), Take.engine.in_(steady),
               func.trim(func.coalesce(Annotation.direction, "")) != "")
        .order_by(Line.order)).all())


@router.post("/generate")
def generate(project_id: str, body: GenerateBody):
    """Queue a job that voices the chosen lines. With dry_run, only say what it would do."""
    if body.which not in WHICH:
        raise HTTPException(400, "Unknown selection.")
    if body.engine and body.engine not in ENGINES:
        raise HTTPException(400, "Unknown engine.")
    with open_session(project_id) as s:
        engine = body.engine or s.get(Project, 1).default_engine
        directed = uses_instructions(engine)
        cond = [*body.filter.conditions(), Line.status.in_(WHICH[body.which])]
        ids = list(s.exec(select(Line.id).where(*cond).order_by(Line.order)).all())
        ignoring = ignoring_direction(s, body.filter.conditions()) if directed and body.which == "todo" else []
        if body.include_ignoring and ignoring:
            ids = list(s.exec(select(Line.id).where(Line.id.in_(set(ids) | set(ignoring)))
                              .order_by(Line.order)).all())
        items, left_out = generation.plan_synth(s, ids, engine)
        seconds = s.exec(select(func.avg(Take.duration))).one() or 4.0
    plan = {"lines": len(items), "left_out": {k: v for k, v in left_out.items() if v},
            "engine": engine, "engine_label": ENGINES[engine]["label"],
            "uses_directions": directed,
            "ignoring_direction": len(ignoring), "including_ignoring": bool(body.include_ignoring and ignoring),
            "undirected": sum(1 for i in items if not i["instruction"]) if directed else 0,
            "estimated_minutes": round(len(items) * seconds * pace_for(settings.load()["generation"]["lines_at_once"]) / 60, 1)}
    if body.dry_run or not items:
        return {"plan": plan, "job": None}
    job = jobs.enqueue(project_id, "synth", {"line_ids": [i["line_id"] for i in items], "engine": engine, "check": body.check},
                       f"Voice {body.filter.describe(len(items))}")
    return {"plan": plan, "job": jobs.job_json(job)}


class DesignBody(BaseModel):
    n: int = 4


@router.post("/voices/{voice_id}/design")
def design(project_id: str, voice_id: int, body: DesignBody):
    with open_session(project_id) as s:
        voice = found(s.get(Voice, voice_id), "voice")
        if not (voice.description or "").strip() or not (voice.ref_text or "").strip():
            raise HTTPException(400, "Describe how the voice sounds and give it a reference sentence first.")
        name = voice.name
    if not 1 <= body.n <= 12:
        raise HTTPException(400, "Design between 1 and 12 candidates at a time.")
    return jobs.job_json(jobs.enqueue(project_id, "design", {"voice_id": voice_id, "n": body.n},
                                      f"Design {body.n} candidate clips for {name}"))


class AuditionBody(BaseModel):
    label: str | None = None        # take the lines from this scene
    line_ids: list[int] | None = None
    count: int = 3


def _roster_of(s, voice_id: int) -> list[str]:
    return [r.who for r in s.exec(select(CastVoice).where(CastVoice.voice_id == voice_id)).all()]


@router.get("/voices/{voice_id}/labels")
def voice_labels(project_id: str, voice_id: int):
    """The scenes a voice speaks in, in script order, for choosing audition
    lines. A voice that speaks nowhere yet, such as a second voice just made
    for a character, is offered the scenes of the characters it's for."""
    speakable = [Line.active == True, Line.skip_reason.is_(None)]  # noqa: E712
    with open_session(project_id) as s:
        query = select(Line.label, func.count(), func.min(Line.order)).group_by(Line.label)
        rows = s.exec(query.where(*speakable, Line.voice_id == voice_id)).all()
        cast = _roster_of(s, voice_id)
        if not rows and cast:
            rows = s.exec(query.where(*speakable, Line.who.in_(cast))).all()
    return {"labels": [{"label": label, "lines": n} for label, n, _ in sorted(rows, key=lambda r: r[2])]}


def _audition_lines(s, voice_id: int, label: str, n: int) -> list[int]:
    """Lines from one scene to try a voice's candidates on. Lines are never
    picked from the whole game, so nothing is voiced from a scene you didn't
    choose. They can be said as written and are nearest a sentence in length:
    long enough to judge the voice, short enough not to wait a minute for each.
    The voice's own lines come first, then lines of the characters it's for;
    narration last, since a voice used for thoughts would get all of it."""
    cast = _roster_of(s, voice_id)
    ours = Line.voice_id == voice_id
    first = case((ours, 0), (Line.who != "", 1), else_=2)
    pool = s.exec(select(Line.id, Line.order).where(
        Line.active == True, or_(ours, Line.who.in_(cast)), Line.label == label,  # noqa: E712
        Line.skip_reason.is_(None), Line.has_variable == False)  # noqa: E712
        .order_by(first, func.abs(func.length(Line.text) - 70)).limit(max(n, 1) * 2)).all()
    return [i for i, _ in sorted(pool[::2] if len(pool) > n else pool, key=lambda r: r[1])][:n]


@router.post("/candidates/{candidate_id}/audition")
def audition(project_id: str, candidate_id: int, body: AuditionBody):
    """Speak real lines with a candidate: the given lines, or a spread of the
    voice's lines from one scene."""
    with open_session(project_id) as s:
        cand = found(s.get(VoiceCandidate, candidate_id), "candidate")
        if not cand.ref_text:
            raise HTTPException(400, "Write down what the clip says first.")
        ids = body.line_ids
        if not ids:
            if not body.label:
                raise HTTPException(400, "Choose the scene to take audition lines from.")
            ids = _audition_lines(s, cand.voice_id, body.label, body.count)
        if not ids:
            raise HTTPException(400, "This voice has no lines in that scene.")
        name = f"{s.get(Voice, cand.voice_id).name}_{cand.number or cand.id}"
    return jobs.job_json(jobs.enqueue(project_id, "audition", {"candidate_id": candidate_id, "line_ids": ids},
                                      f"Audition {name} on {count(len(ids), 'line')}"))


class AuditionAllBody(BaseModel):
    label: str
    count: int = 3


@router.post("/voices/{voice_id}/audition-all")
def audition_all(project_id: str, voice_id: int, body: AuditionAllBody):
    """Try every candidate of a voice on the same lines from one scene, in one
    job: each model loads once, and the candidates can be compared line by line."""
    with open_session(project_id) as s:
        voice = found(s.get(Voice, voice_id), "voice")
        cands = [c.id for c in s.exec(select(VoiceCandidate).where(
            VoiceCandidate.voice_id == voice_id, VoiceCandidate.ref_text.is_not(None))
            .order_by(VoiceCandidate.id)).all()]
        if not cands:
            raise HTTPException(400, "Write down what each candidate clip says first.")
        ids = _audition_lines(s, voice_id, body.label, body.count)
        if not ids:
            raise HTTPException(400, "This voice has no lines in that scene.")
        name = voice.name
    return jobs.job_json(jobs.enqueue(
        project_id, "audition", {"candidate_ids": cands, "line_ids": ids, "voice_id": voice_id},
        f"Try {count(len(cands), 'candidate')} for {name} on {count(len(ids), 'line')}"))


# --- Direction -------------------------------------------------------------------

class AnnotateBody(BaseModel):
    label: str | None = None
    file: str | None = None
    line_ids: list[int] | None = None   # direct these lines, each read with its whole scene
    redo: bool = False
    dry_run: bool = False


MOST_DIRECTED = 5000


@router.post("/annotate")
def start_annotate(project_id: str, body: AnnotateBody):
    """Queue a job that directs one scene, every scene in a file, or chosen lines."""
    if not body.label and not body.file and not body.line_ids:
        raise HTTPException(400, "Choose a scene, a file or some lines to direct.")
    if body.line_ids and len(body.line_ids) > MOST_DIRECTED:
        raise HTTPException(400, f"Direct at most {MOST_DIRECTED:,} lines at a time.")
    chosen = None
    with open_session(project_id) as s:
        if body.line_ids:
            # The chosen lines, scene by scene in script order.
            chosen = {}
            for label, line_id in s.exec(select(Line.label, Line.id).where(
                    Line.id.in_(body.line_ids), Line.active == True).order_by(Line.order)).all():  # noqa: E712
                chosen.setdefault(label, []).append(line_id)
            labels = list(chosen)
        elif body.label:
            labels = [body.label]
        else:
            rows = s.exec(select(Line.label, func.min(Line.order)).where(
                Line.active == True, Line.file == body.file).group_by(Line.label)).all()  # noqa: E712
            labels = [label for label, _ in sorted(rows, key=lambda r: r[1])]
        plan = annotate.plan(s, labels, body.redo, chosen)
    summary = {"scenes": sum(1 for sc in plan if sc["to_direct"]), "lines": sum(sc["to_direct"] for sc in plan),
               "kept": sum(sc.get("kept", 0) for sc in plan), "model": settings.load()["ollama"]["model"]}
    if body.dry_run or summary["lines"] == 0:
        return {"plan": summary, "job": None}
    if chosen is not None:
        where = plan[0]["label"] if summary["scenes"] == 1 else count(summary["scenes"], "scene")
    else:
        where = body.label or (body.file or "").removeprefix("game/")
    job = jobs.enqueue(project_id, "annotate", {"plan": plan, "redo": body.redo},
                       f"Direct {count(summary['lines'], 'line')} in {where}")
    return {"plan": summary, "job": jobs.job_json(job)}


@router.get("/direction-status")
def direction_status(project_id: str, file: str | None = None, label: str | None = None):
    """How much of a scene or file has been directed, for showing what to do next."""
    cond = [*LineFilter(file=file, label=label).conditions(), Line.skip_reason.is_(None)]
    with open_session(project_id) as s:
        total = s.exec(select(func.count()).select_from(Line).where(*cond)).one()
        directed = s.exec(select(func.count(func.distinct(Line.id))).select_from(Line)
                          .join(Annotation, Annotation.line_id == Line.id)
                          .where(*cond, Annotation.is_current == True)).one()  # noqa: E712
        engine = s.get(Project, 1).default_engine
    return {"speakable": total, "directed": directed, "uses_directions": uses_instructions(engine),
            "engine_label": ENGINES[engine]["label"], "model": settings.load()["ollama"]["model"]}


class AnnotationBody(BaseModel):
    emotion: str | None = None
    pace: str | None = "normal"
    direction: str | None = None


@router.put("/lines/{line_id}/annotation")
def edit_annotation(project_id: str, line_id: int, body: AnnotationBody):
    """Write a line's direction by hand. Later directing runs leave it alone."""
    with open_session(project_id) as s:
        line = found(s.get(Line, line_id), "line")
        pace = body.pace if body.pace in ("slow", "normal", "fast") else "normal"
        annotate.set_annotation(s, line, (body.emotion or "").strip() or None, pace,
                                (body.direction or "").strip() or None, annotate.HUMAN)
        s.commit()
        state.recompute_lines(s, [line_id])
    return {"ok": True}


class SceneBody(BaseModel):
    notes: str | None = None        # "" clears them, and the model writes its own next time
    context: str | None = None      # "" clears it


def scene_json(scene: Scene) -> dict:
    return {"label": scene.label, "file": scene.file, "notes": scene.notes, "notes_source": scene.notes_source,
            "context": scene.context}


@router.get("/scenes/{label}")
def get_scene(project_id: str, label: str):
    with open_session(project_id) as s:
        return scene_json(found(s.get(Scene, label), "scene"))


@router.put("/scenes/{label}")
def edit_scene(project_id: str, label: str, body: SceneBody):
    """Write a scene's notes or its place in the story by hand. Only what is sent changes."""
    with open_session(project_id) as s:
        scene = found(s.get(Scene, label), "scene")
        if body.notes is not None:
            scene.notes = body.notes.strip() or None
            scene.notes_source = annotate.HUMAN if scene.notes else None
        if body.context is not None:
            scene.context = body.context.strip() or None
        s.add(scene)
        s.commit()
        return scene_json(scene)


# --- Lab -------------------------------------------------------------------------

class LabBody(BaseModel):
    line_id: int
    text: str
    direction: str | None = None
    pace: str = "normal"
    engine: str
    version_id: int
    count: int = 2


@router.post("/lab")
def lab(project_id: str, body: LabBody):
    """Queue takes of one line with chosen wording, direction, engine and voice version."""
    if body.engine not in ENGINES:
        raise HTTPException(400, "Unknown engine.")
    if not body.text.strip():
        raise HTTPException(400, "Give the line some words to say.")
    if not 1 <= body.count <= 6:
        raise HTTPException(400, "Make between 1 and 6 takes at a time.")
    if body.pace not in state.PACES:
        raise HTTPException(400, "Pace is slow, normal or fast.")
    with open_session(project_id) as s:
        found(s.get(Line, body.line_id), "line")
        found(s.get(VoiceVersion, body.version_id), "voice version")
    params = body.model_dump()
    params["text"] = body.text.strip()
    return jobs.job_json(jobs.enqueue(project_id, "lab", params, f"Lab: {count(body.count, 'take')} of one line"))


class PromoteBody(BaseModel):
    keep_settings: bool = True


def _take_direction(s, line: Line, direction: str, pace: str):
    """Make a direction the line's own, as a person's choice, unless it already
    gives the same instruction. An empty one means "no direction", which the
    director then leaves alone."""
    current = state.current_annotation(s, line.id)
    if state.compose_instruction(direction, pace) != state.instruction_for(current):
        annotate.set_annotation(s, line, current.emotion if current else None, pace, direction, annotate.HUMAN)


def _restore_direction(s, line: Line, take: Take):
    """Bring back the direction a take was made with, if the line's has changed
    since: the newest earlier direction that gives the same instruction becomes
    current again, keeping who wrote it. If none does, what the take heard
    becomes the line's direction, as a person's choice."""
    heard = take.instruction_sent or None
    current = state.current_annotation(s, line.id)
    if heard == state.instruction_for(current):
        return
    for old in s.exec(select(Annotation).where(Annotation.line_id == line.id).order_by(Annotation.id.desc())).all():
        if old.id != (current.id if current else None) and state.instruction_for(old) == heard:
            if current is not None:
                current.is_current = False
                s.add(current)
            old.is_current = True
            s.add(old)
            return
    direction, pace = state.split_instruction(heard) if heard else ("", "normal")
    _take_direction(s, line, direction, pace)


def use_take(s, take: Take):
    """Make a take the one its line uses, so that it counts as up to date where
    it can. A take tried in the Lab brings the words and direction it was asked
    for. Any other take brings back the direction it was made with, but never
    old words: a clip of words the line no longer has is out of date."""
    line = s.get(Line, take.line_id)
    lab = json.loads(take.lab) if take.lab else (
        # Lab takes from before the form was kept: the direction as sent, at normal pace.
        {"direction": take.instruction_sent or "", "pace": "normal"} if take.source == "lab" else None)
    if lab is not None:
        line.spoken_override = None if take.text_sent == line.spoken else take.text_sent
        s.add(line)
        if generation.uses_instructions(take.engine):
            _take_direction(s, line, lab["direction"], lab["pace"])
    elif generation.uses_instructions(take.engine):
        _restore_direction(s, line, take)
    generation.select_take(s, take)


@router.post("/takes/{take_id}/promote")
def promote_take(project_id: str, take_id: int, body: PromoteBody):
    """Use a take for its line (see use_take). Without keep_settings, only select it."""
    with open_session(project_id) as s:
        take = found(s.get(Take, take_id), "take")
        if body.keep_settings:
            use_take(s, take)
        else:
            generation.select_take(s, take)
        s.commit()
        state.recompute_lines(s, [take.line_id])
        return {"ok": True, "line_id": take.line_id}


# --- Checks and review ---------------------------------------------------------------

class QaBody(BaseModel):
    filter: LineFilter = LineFilter()
    recheck: bool = False
    dry_run: bool = False           # only count the clips it would check


@router.post("/qa")
def start_qa(project_id: str, body: QaBody):
    """Queue a Whisper check of the chosen lines' clips (by default, ones not checked yet)."""
    available = qa.whisper_available()
    if not available and not body.dry_run:
        raise HTTPException(400, "Whisper isn't set up. Run “uv run voicecreator setup”, or set its Python in Settings.")
    with open_session(project_id) as s:
        q = select(Take.id).join(Line, Line.id == Take.line_id).where(
            Take.status == "selected", *body.filter.conditions())
        if not body.recheck:
            q = q.where(Take.transcript.is_(None))
        ids = list(s.exec(q.order_by(Line.order)).all())
    if body.dry_run:
        return {"clips": len(ids), "job": None, "whisper": available}
    if not ids:
        return {"clips": 0, "job": None}
    return {"clips": len(ids), "job": jobs.job_json(
        jobs.enqueue(project_id, "qa", {"take_ids": ids}, f"Check {count(len(ids), 'clip')}"))}


# --- Takes -----------------------------------------------------------------------

@router.post("/takes/{take_id}/{action}")
def take_action(project_id: str, take_id: int, action: str):
    """select: use this take for its line. reject: never use it. approve / unapprove: lock the line."""
    with open_session(project_id) as s:
        take = found(s.get(Take, take_id), "take")
        if action == "select":
            generation.select_take(s, take)
        elif action == "reject":
            take.status, take.approved = "rejected", False
        elif action == "approve":
            if take.status != "selected":
                use_take(s, take)
            take.approved = True
        elif action == "unapprove":
            take.approved = False
        else:
            raise HTTPException(404, "Not found.")
        s.add(take)
        s.commit()
        state.recompute_lines(s, [take.line_id])
        return {"ok": True, "line_id": take.line_id}


def _delete_takes(project_id: str, s, takes: list[Take]) -> int:
    """Remove takes and their audio for good."""
    lines = {t.line_id for t in takes}
    for take in takes:
        (db.project_dir(project_id) / take.file).unlink(missing_ok=True)
        s.delete(take)
    s.commit()
    state.recompute_lines(s, list(lines))
    return len(takes)


@router.delete("/takes/{take_id}")
def delete_take(project_id: str, take_id: int):
    with open_session(project_id) as s:
        take = found(s.get(Take, take_id), "take")
        if take.status == "selected":
            raise HTTPException(400, "This is the clip the line uses. Choose another take first, then delete this one.")
        line_id = take.line_id
        _delete_takes(project_id, s, [take])
        return {"ok": True, "line_id": line_id}


@router.delete("/lines/{line_id}/takes")
def delete_unused_takes(project_id: str, line_id: int):
    """Clear a line's takes, keeping only the one it uses."""
    with open_session(project_id) as s:
        found(s.get(Line, line_id), "line")
        takes = list(s.exec(select(Take).where(Take.line_id == line_id, Take.status != "selected")).all())
        return {"ok": True, "line_id": line_id, "deleted": _delete_takes(project_id, s, takes)}


# --- Install ----------------------------------------------------------------------

def _paths(project_id: str):
    with db.session(project_id) as s:
        return Path(s.get(Project, 1).game_path), db.project_dir(project_id)


@router.get("/install")
def install_status(project_id: str):
    with open_session(project_id) as s:
        project = s.get(Project, 1)
        out = hook.status(s, Path(project.game_path), db.project_dir(project_id))
        out["game_path"] = project.game_path
        packs = sorted((db.project_dir(project_id) / "exports").glob("*.zip"), key=lambda p: -p.stat().st_mtime)
        out["packs"] = [{"name": p.name, "size_bytes": p.stat().st_size} for p in packs[:5]]
        return out


@router.post("/install")
def install(project_id: str):
    game, folder = _paths(project_id)

    def run(report):
        with db.session(project_id) as s:
            n = hook.install(s, game, folder, report)
            project = s.get(Project, 1)
            project.installed_at = now()
            s.add(project)
            s.commit()
        report.update(f"Installed {n:,} clips into the game.")

    return jobs.job_json(jobs.start(project_id, "install", run, "Install audio into the game"))


@router.post("/uninstall")
def uninstall(project_id: str):
    with open_session(project_id):
        pass
    game, _ = _paths(project_id)
    return {"removed": hook.uninstall(game)}


@router.post("/export")
def export(project_id: str):
    with open_session(project_id) as s:
        title = s.get(Project, 1).name
    _, folder = _paths(project_id)
    dest = folder / "exports" / f"{db.slugify(title)}_voice_pack_{now():%Y%m%d_%H%M}.zip"

    def run(report):
        with db.session(project_id) as s:
            n = hook.export_pack(s, folder, dest, report, title)
        report.update(f"Packed {n:,} clips into {dest.name}.")

    return jobs.job_json(jobs.start(project_id, "export", run, "Build a voice pack"))


@router.get("/exports/{name}")
def download_pack(project_id: str, name: str):
    path = db.project_dir(project_id) / "exports" / Path(name).name
    if not path.is_file():
        raise HTTPException(404, "No such voice pack.")
    return FileResponse(path, filename=path.name)
