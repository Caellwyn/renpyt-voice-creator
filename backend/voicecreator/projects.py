"""Creating projects and filling them from a game."""
import json
from pathlib import Path

from sqlalchemy import func, insert, update
from sqlmodel import Session, select

from . import db, jobs, state, textrules
from .models import Character, Job, Line, Project, Scene, now
from .renpy import characters as rpy_characters
from .renpy import detect as rpy_detect
from .renpy import extract as rpy_extract
from .renpy import text as rpy_text

CHUNK = 5000


class ProjectError(ValueError):
    pass


def create(game_path: str, name: str | None = None) -> str:
    """Make a project for a game folder and start extracting it. Returns its ID."""
    info = rpy_detect.detect(game_path)
    if info["problems"]:
        raise ProjectError(" ".join(info["problems"]))
    name = (name or "").strip() or info["name"]
    base = db.slugify(name)
    project_id, n = base, 2
    while (db.projects_root() / project_id).exists():
        project_id, n = f"{base}_{n}", n + 1
    db.engine_for(project_id, create=True)
    with db.session(project_id) as s:
        s.add(Project(id=1, name=name, game_path=info["game_path"], launcher=info["launcher"],
                      python_path=info["python"], renpy_version=info["renpy_version"],
                      state_version=state.STATE_VERSION))
        s.commit()
    start_extraction(project_id)
    return project_id


def start_extraction(project_id: str) -> Job:
    return jobs.start(project_id, "extract", lambda report: _extract(project_id, report),
                      "Extract the game's lines")


def _extract(project_id: str, report: jobs.Reporter):
    with db.session(project_id) as s:
        project = s.get(Project, 1)
    game = Path(project.game_path)
    # Re-detect: a game update can rename the launcher.
    info = rpy_detect.detect(str(game))
    if info["problems"]:
        raise ProjectError(" ".join(info["problems"]))

    report.update("Running Ren'Py's dialogue export. This takes about a minute for a large game.",
                  progress=None)
    tab = db.project_dir(project_id) / rpy_extract.TAB_NAME
    output = rpy_extract.run_dialogue_export(game, info["python"], info["launcher"], tab)
    report.update(log=output)

    report.update("Reading the exported lines…", progress=0.6)
    rows, bad = rpy_extract.read_dialogue_tab(tab)
    if not rows:
        raise ProjectError("Ren'Py's export contained no dialogue lines.")
    # Names in the source win; a game that ships only compiled scripts has none,
    # and the app's own export reads them from the running game instead.
    names = {**rpy_extract.read_engine_characters(tab), **rpy_characters.read_characters(game)}

    report.update(f"Saving {len(rows):,} lines…", progress=0.75)
    with db.session(project_id) as s:
        counts = ingest(s, rows, names)
        project = s.get(Project, 1)
        project.launcher, project.python_path = info["launcher"], info["python"]
        project.renpy_version, project.extracted_at = info["renpy_version"], now()
        s.add(project)
        s.commit()
        report.update("Working out voices and statuses…", progress=0.9)
        state.recompute(s)

    # Which scene comes first in play, for suggesting where to start. Best effort.
    report.update("Following the story from its start…", progress=0.95)
    order, note = rpy_extract.run_story_walk(game, info["python"], info["launcher"],
                                             db.project_dir(project_id) / "story_order.txt")
    with db.session(project_id) as s:
        set_story_order(s, order or [])
    report.update(log=f"Story order: {len(order)} labels reached from start." if order
                  else f"The story's order couldn't be followed, so scenes keep file order.\n{note}")

    summary = f"{counts['total']:,} lines in {counts['files']} files"
    changes = [f"{counts[k]:,} {k}" for k in ("added", "changed", "removed") if counts[k] and counts["existing"]]
    if changes:
        summary += " (" + ", ".join(changes) + ")"
    if bad:
        summary += f"; {bad} unreadable rows skipped"
    report.update(summary + ".")


def set_story_order(s: Session, order: list[str]):
    """Record each scene's place in the order play reaches it. Commits."""
    s.exec(update(Scene).values(story_order=None))
    for n, label in enumerate(order):
        s.exec(update(Scene).where(Scene.label == label).values(story_order=n))
    s.commit()


def line_fields(row: dict, order: int, names: dict) -> dict:
    raw = row["raw"]
    text = rpy_text.display_text(raw)
    display_name = (names.get(row["who"]) or {}).get("display_name") or ""
    return {
        "ident": row["ident"], "file": row["file"], "line_no": row["line_no"],
        "label": rpy_text.label_of(row["ident"]), "order": order, "who": row["who"],
        "raw": raw, "text": text, "spoken": rpy_text.spoken_text(text),
        "emphasis": json.dumps(rpy_text.emphasis(raw), ensure_ascii=False),
        "skip_reason": rpy_text.skip_reason(text),
        "has_variable": rpy_text.has_variable(raw), "has_tags": rpy_text.has_tags(raw),
        "is_extend": row["who"] == "extend", "multi_speaker": "&" in display_name,
        "active": True,
    }


def ingest(session: Session, rows: list[dict], names: dict) -> dict:
    """Bring the Line, Scene and Character tables in step with an export.

    Lines are matched by ID. New IDs are added, known ones updated in place
    (keeping their overrides, takes and annotations), and IDs no longer in the
    game are marked inactive. Does not commit.
    """
    existing = dict(session.exec(select(Line.ident, Line.id)).all())
    old_text = dict(session.exec(select(Line.ident, Line.raw)).all()) if existing else {}
    new, changed, seen = [], [], set()
    n_changed = 0
    for order, row in enumerate(rows):
        if row["ident"] in seen:            # Ren'Py makes IDs unique; be safe anyway
            continue
        seen.add(row["ident"])
        fields = line_fields(row, order, names)
        line_id = existing.get(row["ident"])
        if line_id is None:
            new.append(fields)
        else:
            changed.append({"id": line_id, **fields})
            n_changed += old_text[row["ident"]] != row["raw"]

    for start in range(0, len(new), CHUNK):
        session.exec(insert(Line), params=new[start:start + CHUNK])
    for start in range(0, len(changed), CHUNK):
        session.exec(update(Line), params=changed[start:start + CHUNK])
    gone = [line_id for ident, line_id in existing.items() if ident not in seen]
    for start in range(0, len(gone), 500):
        session.exec(update(Line).where(Line.id.in_(gone[start:start + 500])).values(active=False))

    # The project's own pronunciations and skip rules, and the user's skip choices.
    session.flush()
    textrules.apply(session)

    # Scenes: one per label, keeping any notes already written.
    known = {sc.label: sc for sc in session.exec(select(Scene)).all()}
    firsts = {}
    for row in rows:
        firsts.setdefault(rpy_text.label_of(row["ident"]), row)
    fresh = []
    for label, row in firsts.items():
        scene = known.get(label)
        if scene is None:
            fresh.append({"label": label, "file": row["file"], "first_line": row["line_no"]})
        elif (scene.file, scene.first_line) != (row["file"], row["line_no"]):
            scene.file, scene.first_line = row["file"], row["line_no"]
            session.add(scene)
    for start in range(0, len(fresh), CHUNK):
        session.exec(insert(Scene), params=fresh[start:start + CHUNK])

    # Characters: everyone who speaks, with a name and colour where the source gives one.
    have = {c.who: c for c in session.exec(select(Character)).all()}
    for who in sorted({r["who"] for r in rows}):
        meta = names.get(who) or {}
        char = have.get(who) or Character(who=who)
        char.display_name = meta.get("display_name") or char.display_name
        char.color = meta.get("color") or char.color
        session.add(char)

    return {"total": len(seen), "files": len({r["file"] for r in rows}), "existing": len(existing),
            "added": len(new), "changed": int(n_changed), "removed": len(gone)}


def latest_job(session: Session, job_type: str | None = None) -> Job | None:
    q = select(Job).order_by(Job.id.desc())
    if job_type:
        q = q.where(Job.type == job_type)
    return session.exec(q).first()


def status_counts(session: Session) -> dict:
    rows = session.exec(select(Line.status, func.count()).where(Line.active == True)  # noqa: E712
                        .group_by(Line.status)).all()
    counts = {st: 0 for st in state.STATUSES}
    counts.update(dict(rows))
    counts["total"] = sum(n for _, n in rows)
    return counts
