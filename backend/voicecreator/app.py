"""FastAPI application: the JSON API under /api, plus the built frontend at /."""
import json
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select

from . import __version__, db, generation, gpu, jobs, projects, routes_bulk, routes_cast, routes_jobs, routes_project, state, textrules
from .engines.registry import ENGINES
from .jobs import job_json
from .linequery import ACTIVE, LineFilter
from .models import Annotation, Job, Line, Project, Scene, Take, Voice, VoiceRule
from .renpy import detect as rpy_detect
from .web import found, iso, open_session, project_file

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_app):
    for project_id in db.list_project_ids():
        jobs.fail_interrupted(project_id)
    yield
    gpu.shutdown()


app = FastAPI(title="Ren'Py Voice Creator", version=__version__, lifespan=lifespan)


def project_json(project_id: str, s) -> dict:
    p = s.get(Project, 1)
    return {
        "id": project_id, "name": p.name, "game_path": p.game_path,
        "renpy_version": p.renpy_version, "launcher": p.launcher, "python_path": p.python_path,
        "extracted_at": iso(p.extracted_at), "default_engine": p.default_engine,
        "installed_at": iso(p.installed_at),
        "folder": str(db.project_dir(project_id)), "story_brief": p.story_brief,
        "first_scene": p.first_scene, "voices": s.exec(select(func.count()).select_from(Voice)).one(),
        "counts": projects.status_counts(s),
        "extract_job": job_json(projects.latest_job(s, "extract")),
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__}


# --- Projects ---------------------------------------------------------------

@app.get("/api/projects")
def list_projects():
    out = []
    for project_id in db.list_project_ids():
        with db.session(project_id) as s:
            if s.get(Project, 1):
                out.append(project_json(project_id, s))
    return {"projects": out, "root": str(db.projects_root())}


@app.get("/api/detect")
def detect_game(game_path: str):
    return rpy_detect.detect(game_path)


class NewProject(BaseModel):
    game_path: str
    name: str | None = None


@app.post("/api/projects")
def create_project(body: NewProject):
    try:
        project_id = projects.create(body.game_path, body.name)
    except projects.ProjectError as exc:
        raise HTTPException(400, str(exc))
    with db.session(project_id) as s:
        return project_json(project_id, s)


@app.get("/api/projects/{project_id}")
def get_project(project_id: str):
    with open_session(project_id) as s:
        return project_json(project_id, s)


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str):
    """Remove a project and everything in its folder: clips, reference clips
    and voice packs. The game itself is not touched."""
    with open_session(project_id) as s:
        if s.exec(select(Job).where(Job.status.in_(jobs.ACTIVE))).first():
            raise HTTPException(400, "A job is still running in this project. Cancel it on the Jobs tab first.")
    generation.forget_project(project_id)
    db.forget(project_id)
    try:
        shutil.rmtree(db.project_dir(project_id))
    except OSError as exc:
        raise HTTPException(500, f"Couldn't remove every file in the project's folder: {exc}")
    return {"ok": True}


class ProjectChanges(BaseModel):
    name: str | None = None
    default_engine: str | None = None
    story_brief: str | None = None          # "" clears it
    first_scene: str | None = None          # a label, or "" to put choosing one off


@app.patch("/api/projects/{project_id}")
def update_project(project_id: str, body: ProjectChanges):
    with open_session(project_id) as s:
        project = s.get(Project, 1)
        if body.name and body.name.strip():
            project.name = body.name.strip()
        if body.story_brief is not None:
            project.story_brief = body.story_brief.strip() or None
        if body.first_scene is not None:
            if body.first_scene and s.get(Scene, body.first_scene) is None:
                raise HTTPException(400, "There is no scene with that label.")
            project.first_scene = body.first_scene
        if body.default_engine:
            if body.default_engine not in ENGINES:
                raise HTTPException(400, "Unknown engine.")
            # Only new takes change: a clip keeps whichever engine made it (state.py).
            project.default_engine = body.default_engine
        s.add(project)
        s.commit()
        return project_json(project_id, s)


@app.post("/api/projects/{project_id}/extract")
def extract(project_id: str):
    with open_session(project_id):
        pass
    return job_json(projects.start_extraction(project_id))


@app.get("/api/projects/{project_id}/tree")
def tree(project_id: str):
    """Files, then labels, each with line counts by status."""
    with open_session(project_id) as s:
        rows = s.exec(select(Line.file, Line.label, Line.status, func.count(), func.min(Line.order))
                      .where(ACTIVE).group_by(Line.file, Line.label, Line.status)).all()
    files = {}
    for file, label, status, n, first in rows:
        f = files.setdefault(file, {"file": file, "counts": {}, "labels": {}})
        f["counts"][status] = f["counts"].get(status, 0) + n
        lab = f["labels"].setdefault(label, {"label": label, "counts": {}, "first": first})
        lab["counts"][status] = lab["counts"].get(status, 0) + n
        lab["first"] = min(lab["first"], first)
    out = []
    for f in sorted(files.values(), key=lambda f: f["file"].lower()):
        f["labels"] = sorted(f["labels"].values(), key=lambda lab: lab["first"])
        out.append(f)
    return {"files": out}


def line_json(line: Line) -> dict:
    return {
        "id": line.id, "ident": line.ident, "file": line.file, "line_no": line.line_no,
        "label": line.label, "order": line.order, "who": line.who, "text": line.text,
        "status": line.status, "voice_id": line.voice_id, "thought": line.thought,
        "skip_reason": line.skip_reason,
        "flags": [name for name, on in (("variable", line.has_variable), ("tags", line.has_tags),
                                        ("extend", line.is_extend), ("multi-speaker", line.multi_speaker)) if on],
    }


def line_filter(file: str | None = None, label: str | None = None,
                status: list[str] | None = Query(None), who: str | None = None,
                voice: str | None = None, q: str | None = None) -> LineFilter:
    return LineFilter(file=file, label=label, status=status, who=who, voice=voice, q=q)


@app.get("/api/projects/{project_id}/lines")
def lines(project_id: str, flt: LineFilter = Depends(line_filter),
          offset: int = 0, limit: int = Query(200, le=1000)):
    cond = flt.conditions()
    with open_session(project_id) as s:
        total = s.exec(select(func.count()).select_from(Line).where(*cond)).one()
        rows = s.exec(select(Line).where(*cond).order_by(Line.order).offset(offset).limit(limit)).all()
        ids = [r.id for r in rows]
        directions = dict(s.exec(select(Annotation.line_id, Annotation.direction).where(
            Annotation.line_id.in_(ids), Annotation.is_current == True)).all())  # noqa: E712
        takes = {line_id: (take_id, flags, heard is not None) for line_id, take_id, flags, heard in s.exec(
            select(Take.line_id, Take.id, Take.qa_flags, Take.transcript).where(
                Take.line_id.in_(ids), Take.status == "selected")).all()}
        out = []
        for r in rows:
            item = line_json(r)
            item["direction"] = directions.get(r.id)
            take_id, flags, checked = takes.get(r.id, (None, "[]", False))
            item["take_id"] = take_id
            item["checked"] = checked       # Whisper has listened to the clip in use
            item["audio"] = f"/api/projects/{project_id}/takes/{take_id}/audio" if take_id else None
            item["qa_flags"] = [f["kind"] for f in json.loads(flags)]
            out.append(item)
    return {"total": total, "offset": offset, "lines": out}


PLAYABLE = ("voiced", "flagged", "stale", "approved")      # statuses of lines that have a clip in use


# Registered before /lines/{line_id}, which would otherwise take "next-clip" for a line ID.
@app.get("/api/projects/{project_id}/lines/next-clip")
def next_clip(project_id: str, flt: LineFilter = Depends(line_filter),
              start: int | None = None, after: int | None = None):
    """The next line among those shown that has a clip, for playing them one
    after another: from line `start` (itself, if it has a clip), or the first
    after line `after`. Found by script order, so a line that drops out of the
    filters while playing (approved, say) doesn't make the next one skip.
    `index` is its row among the lines shown, for scrolling to it."""
    cond = flt.conditions()
    with open_session(project_id) as s:
        query = select(Line).where(*cond, Line.status.in_(PLAYABLE))
        ref_id = start if start is not None else after
        ref = s.get(Line, ref_id) if ref_id is not None else None
        if ref is not None:
            query = query.where(Line.order >= ref.order if start is not None else Line.order > ref.order)
        line = s.exec(query.order_by(Line.order).limit(1)).first()
        if line is None:
            return {"line": None, "index": None}
        index = s.exec(select(func.count()).select_from(Line).where(*cond, Line.order < line.order)).one()
        take_id = s.exec(select(Take.id).where(Take.line_id == line.id, Take.status == "selected")).first()
    return {"line": {**line_json(line), "take_id": take_id,
                     "audio": f"/api/projects/{project_id}/takes/{take_id}/audio" if take_id else None},
            "index": index}


def take_json(project_id: str, t: Take, line: Line, inputs: state.Inputs) -> dict:
    return {
        "id": t.id, "status": t.status, "approved": t.approved, "engine": t.engine,
        "model": t.model, "text_sent": t.text_sent, "instruction_sent": t.instruction_sent,
        "duration": t.duration, "source": t.source, "created_at": iso(t.created_at),
        "voice_version_id": t.voice_version_id, "voice_version": inputs.version_label(t.voice_version_id),
        "transcript": t.transcript, "qa_flags": json.loads(t.qa_flags),
        "stale_reasons": state.stale_reasons(line, t, inputs) if t.status == "selected" else [],
        "differs": state.take_differs(line, t, inputs),
        "lab": json.loads(t.lab) if t.lab else None,
        "audio": f"/api/projects/{project_id}/takes/{t.id}/audio",
    }


def line_detail_json(project_id: str, s, line: Line) -> dict:
    inputs = state.Inputs(s)
    out = line_json(line)
    out.update({"raw": line.raw, "spoken": state.effective_spoken(line), "spoken_default": line.spoken,
                "spoken_override": line.spoken_override, "emphasis": json.loads(line.emphasis)})
    scene = s.get(Scene, line.label)
    out["scene"] = {"label": line.label, "notes": scene.notes if scene else None,
                    "notes_source": scene.notes_source if scene else None}
    own = s.exec(select(VoiceRule).where(
        VoiceRule.who == line.who, VoiceRule.scope == "lines", VoiceRule.file == line.file,
        VoiceRule.first_line == line.line_no, VoiceRule.last_line == line.line_no)).first()
    out["own_rule"] = {"id": own.id, "voice_id": own.voice_id, "thought": own.thought} if own else None
    out["annotations"] = [
        {"id": a.id, "emotion": a.emotion, "pace": a.pace, "direction": a.direction,
         "source": a.source, "is_current": a.is_current, "created_at": iso(a.created_at)}
        for a in s.exec(select(Annotation).where(Annotation.line_id == line.id)
                        .order_by(Annotation.is_current.desc(), Annotation.id.desc())).all()]
    out["takes"] = [take_json(project_id, t, line, inputs) for t in
                    # The one in use first, then newest to oldest.
                    s.exec(select(Take).where(Take.line_id == line.id)
                           .order_by((Take.status == "selected").desc(), Take.id.desc())).all()]
    return out


@app.get("/api/projects/{project_id}/lines/{line_id}")
def line_detail(project_id: str, line_id: int):
    with open_session(project_id) as s:
        return line_detail_json(project_id, s, found(s.get(Line, line_id), "line"))


class LineChanges(BaseModel):
    spoken_override: str | None = None      # "" clears it
    skip: bool | None = None                # true: don't voice this line; false: voice it after all


@app.patch("/api/projects/{project_id}/lines/{line_id}")
def update_line(project_id: str, line_id: int, body: LineChanges):
    with open_session(project_id) as s:
        line = found(s.get(Line, line_id), "line")
        if body.spoken_override is not None:
            line.spoken_override = body.spoken_override.strip() or None
        if body.skip is not None:
            # Remembered separately so a later extraction doesn't undo the choice.
            line.skip_manual = body.skip
            line.skip_reason = textrules.MANUAL_SKIP if body.skip else None
        s.add(line)
        s.commit()
        state.recompute_lines(s, [line_id])
        return line_detail_json(project_id, s, s.get(Line, line_id))


@app.get("/api/projects/{project_id}/takes/{take_id}/audio")
def take_audio(project_id: str, take_id: int):
    with open_session(project_id) as s:
        take = found(s.get(Take, take_id), "take")
    return project_file(project_id, take.file)


app.include_router(routes_cast.router)
app.include_router(routes_bulk.router)
app.include_router(routes_jobs.app_router)
app.include_router(routes_jobs.router)
app.include_router(routes_project.app_router)
app.include_router(routes_project.router)


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def api_not_found(path: str):
    raise HTTPException(404, "Not found.")


# Serve the built frontend when it exists (npm run build). During development
# the Vite dev server serves the UI and proxies /api here instead.
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        target = FRONTEND_DIST / path
        if path and target.is_file():
            return FileResponse(target)
        return FileResponse(FRONTEND_DIST / "index.html")
