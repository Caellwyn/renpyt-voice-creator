"""Cast, voice rules, voices, candidates and versions."""
import io
import json
import re
import shutil
import unicodedata
from pathlib import Path, PurePosixPath

import soundfile as sf
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import Session, select

from . import db, roster, state
from .models import (CastVoice, Character, Line, Take, Voice, VoiceCandidate, VoiceRule,
                     VoiceVersion, now)
from .web import found, iso, open_session, project_file

router = APIRouter(prefix="/api/projects/{project_id}")
ACTIVE = Line.active == True  # noqa: E712


def voice_slug(name: str) -> str:
    """A voice's name: letters of any alphabet, digits, _ and -."""
    return re.sub(r"[^\w-]+", "_", name.strip()).strip("_").lower() or "voice"


def folder_for(voice_id: int, name: str) -> str:
    """A new voice's folder: its ID keeps it unique, and only plain ASCII goes
    into the path, so no name can clash with another or with Windows."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return f"voices/{voice_id}-{re.sub(r'[^a-z0-9]+', '-', plain.lower()).strip('-') or 'voice'}"


def voice_dir(voice: Voice) -> str:
    return voice.folder or f"voices/{voice.name}"


# --- Cast -------------------------------------------------------------------

@router.get("/speakers")
def speakers(project_id: str, label: str | None = None):
    """Everyone who speaks, with line counts, the voices their lines resolve
    to, and the voices on their roster. With a label, only who speaks in that
    scene, counted there."""
    cond = [ACTIVE] + ([Line.label == label] if label else [])
    with open_session(project_id) as s:
        chars = {c.who: c for c in s.exec(select(Character)).all()}
        rows = s.exec(select(Line.who, Line.voice_id, func.count(),
                             func.sum(func.iif(Line.skip_reason.is_(None), 1, 0)))
                      .where(*cond).group_by(Line.who, Line.voice_id)).all()
        rosters = roster.by_character(s)
    out = {}
    for who, voice_id, n, speakable in rows:
        c = chars.get(who)
        item = out.setdefault(who, {"who": who, "display_name": c.display_name if c else None,
                                    "color": c.color if c else None, "lines": 0, "speakable": 0,
                                    "unassigned": 0, "voices": {}, "roster": rosters.get(who, [])})
        item["lines"] += n
        item["speakable"] += speakable
        if voice_id is None:
            item["unassigned"] += speakable
        else:
            item["voices"][voice_id] = speakable
    return {"speakers": sorted(out.values(), key=lambda i: -i["lines"])}


@router.get("/speakers/labels")
def speaker_labels(project_id: str, who: str = ""):
    """Where one speaker's lines are, label by label, and whose voice each
    label's lines get. This is how narration and '???' are sorted out."""
    with open_session(project_id) as s:
        rows = s.exec(select(Line.file, Line.label, Line.voice_id, func.count(), func.min(Line.order))
                      .where(ACTIVE, Line.who == who, Line.skip_reason.is_(None))
                      .group_by(Line.file, Line.label, Line.voice_id)).all()
    labels = {}
    for file, label, voice_id, n, first in rows:
        item = labels.setdefault(label, {"label": label, "file": file, "lines": 0, "first": first, "voices": {}})
        item["lines"] += n
        item["first"] = min(item["first"], first)
        item["voices"]["none" if voice_id is None else voice_id] = n
    return {"labels": sorted(labels.values(), key=lambda i: i["first"])}


# --- Voice rules ------------------------------------------------------------

class RuleBody(BaseModel):
    who: str = ""
    voice_id: int | None = None
    scope: str = "global"
    file: str | None = None
    label: str | None = None
    first_line: int | None = None
    last_line: int | None = None
    thought: bool = False
    note: str | None = None


def clean_rule(s: Session, body: RuleBody) -> dict:
    if body.scope not in state.SCOPES:
        raise HTTPException(400, "A rule's scope is global, file, label or lines.")
    if body.voice_id is not None and s.get(Voice, body.voice_id) is None:
        raise HTTPException(400, "That voice doesn't exist.")
    data = body.model_dump()
    if body.scope in ("file", "lines") and not body.file:
        raise HTTPException(400, "Choose the file this rule applies to.")
    if body.scope == "label" and not body.label:
        raise HTTPException(400, "Choose the label this rule applies to.")
    if body.scope == "lines":
        if body.first_line is None or body.last_line is None or body.first_line > body.last_line:
            raise HTTPException(400, "Give the first and last line numbers of the range.")
    # Keep only the fields the scope uses, so a rule reads the same as it behaves.
    if body.scope != "label":
        data["label"] = None
    if body.scope not in ("file", "lines"):
        data["file"] = None
    if body.scope != "lines":
        data["first_line"] = data["last_line"] = None
    return data


def rule_json(rule: VoiceRule, matching: int | None = None) -> dict:
    out = {k: getattr(rule, k) for k in ("id", "who", "voice_id", "scope", "file", "label",
                                         "first_line", "last_line", "thought", "note")}
    if matching is not None:
        out["matching"] = matching
    return out


def count_matching(s: Session, rule: VoiceRule) -> int:
    return s.exec(select(func.count()).select_from(Line).where(
        ACTIVE, Line.skip_reason.is_(None), *state._rule_condition(rule))).one()


@router.get("/rules")
def list_rules(project_id: str):
    with open_session(project_id) as s:
        rules = sorted(s.exec(select(VoiceRule)).all(), key=state._rule_order)
        return {"rules": [rule_json(r, count_matching(s, r)) for r in rules]}


@router.post("/rules/preview")
def preview_rule(project_id: str, body: RuleBody):
    """How many speakable lines a rule would cover, and a few of them."""
    with open_session(project_id) as s:
        rule = VoiceRule(**clean_rule(s, body))
        cond = [ACTIVE, Line.skip_reason.is_(None), *state._rule_condition(rule)]
        total = s.exec(select(func.count()).select_from(Line).where(*cond)).one()
        sample = s.exec(select(Line).where(*cond).order_by(Line.order).limit(5)).all()
        return {"matching": total,
                "sample": [{"file": l.file, "line_no": l.line_no, "label": l.label, "text": l.text}
                           for l in sample]}


@router.post("/rules")
def create_rule(project_id: str, body: RuleBody):
    with open_session(project_id) as s:
        data = clean_rule(s, body)
        # One rule per speaker and scope target: a second one replaces the first.
        same = s.exec(select(VoiceRule).where(
            VoiceRule.who == data["who"], VoiceRule.scope == data["scope"],
            VoiceRule.file.is_(data["file"]) if data["file"] is None else VoiceRule.file == data["file"],
            VoiceRule.label.is_(data["label"]) if data["label"] is None else VoiceRule.label == data["label"],
        )).all()
        rule = next((r for r in same if (r.first_line, r.last_line) == (data["first_line"], data["last_line"])), None)
        rule = rule or VoiceRule()
        for k, v in data.items():
            setattr(rule, k, v)
        s.add(rule)
        roster.add(s, rule.who, rule.voice_id)
        s.commit()
        state.recompute(s)
        return rule_json(rule)


@router.patch("/rules/{rule_id}")
def update_rule(project_id: str, rule_id: int, body: RuleBody):
    with open_session(project_id) as s:
        rule = found(s.get(VoiceRule, rule_id), "rule")
        for k, v in clean_rule(s, body).items():
            setattr(rule, k, v)
        s.add(rule)
        roster.add(s, rule.who, rule.voice_id)
        s.commit()
        state.recompute(s)
        return rule_json(rule)


@router.delete("/rules/{rule_id}")
def delete_rule(project_id: str, rule_id: int):
    with open_session(project_id) as s:
        s.delete(found(s.get(VoiceRule, rule_id), "rule"))
        s.commit()
        state.recompute(s)
    return {"ok": True}


# --- Voices -----------------------------------------------------------------

class VoiceBody(BaseModel):
    name: str | None = None
    description: str | None = None
    annotator_brief: str | None = None
    notes: str | None = None
    ref_text: str | None = None


def candidate_label(voice_name: str, c: VoiceCandidate) -> str:
    return f"{voice_name}_{c.number or c.id}"


def number_old_candidates(s: Session, project_id: str):
    """Projects made before candidates had numbers: number them in the order
    they were made, and work out which candidate each version came from by
    comparing the clips."""
    folder = db.project_dir(project_id)
    unnumbered = s.exec(select(VoiceCandidate).where(VoiceCandidate.number.is_(None))
                        .order_by(VoiceCandidate.id)).all()
    if not unnumbered:
        return
    voices = {v.id: v for v in s.exec(select(Voice)).all()}
    for cand in unnumbered:
        voice = voices[cand.voice_id]
        voice.candidates_made += 1
        cand.number = voice.candidates_made
        s.add(cand)
        s.add(voice)
    candidates = s.exec(select(VoiceCandidate)).all()
    for version in s.exec(select(VoiceVersion).where(VoiceVersion.candidate_label.is_(None))).all():
        try:
            clip = (folder / version.ref_clip).read_bytes()
        except OSError:
            continue
        for cand in candidates:
            path = folder / cand.file
            if cand.voice_id == version.voice_id and path.is_file() and path.read_bytes() == clip:
                version.candidate_id = cand.id
                version.candidate_label = candidate_label(voices[cand.voice_id].name, cand)
                s.add(version)
                break
    s.commit()


def candidate_json(project_id: str, c: VoiceCandidate, voice_name: str = "",
                   versions: list[VoiceVersion] = ()) -> dict:
    mine = [v for v in versions if v.candidate_id == c.id]
    return {"id": c.id, "label": candidate_label(voice_name, c), "number": c.number,
            "used_as": [v.number for v in mine], "is_current": any(v.is_current for v in mine),
            "ref_text": c.ref_text, "design_description": c.design_description,
            "design_engine": c.design_engine, "origin": c.origin, "note": c.note,
            "created_at": iso(c.created_at),
            "auditions": [{**a, "audio": f"/api/projects/{project_id}/candidates/{c.id}/auditions/{a['line_id']}"}
                          for a in json.loads(c.auditions)],
            "audio": f"/api/projects/{project_id}/candidates/{c.id}/audio"}


@router.get("/voices")
def voices(project_id: str):
    with open_session(project_id) as s:
        number_old_candidates(s, project_id)
        lines_by_voice = dict(s.exec(select(Line.voice_id, func.count()).where(
            ACTIVE, Line.voice_id.is_not(None), Line.skip_reason.is_(None)).group_by(Line.voice_id)).all())
        takes_by_version = dict(s.exec(select(Take.voice_version_id, func.count()).where(
            Take.status == "selected").group_by(Take.voice_version_id)).all())
        all_takes_by_version = dict(s.exec(select(Take.voice_version_id, func.count())
                                           .group_by(Take.voice_version_id)).all())
        rules = s.exec(select(VoiceRule)).all()
        candidates = s.exec(select(VoiceCandidate).order_by(VoiceCandidate.id.desc())).all()
        casts = roster.by_voice(s)
        out = []
        for v in s.exec(select(Voice).order_by(Voice.name)).all():
            versions = s.exec(select(VoiceVersion).where(VoiceVersion.voice_id == v.id)
                              .order_by(VoiceVersion.number.desc())).all()
            out.append({
                "id": v.id, "name": v.name, "description": v.description,
                "annotator_brief": v.annotator_brief, "notes": v.notes, "ref_text": v.ref_text,
                "speakable_lines": lines_by_voice.get(v.id, 0),
                "cast": casts.get(v.id, []),
                "rules": [rule_json(r) for r in rules if r.voice_id == v.id],
                "candidates": [candidate_json(project_id, c, v.name, versions)
                               for c in candidates if c.voice_id == v.id],
                "versions": [{
                    "id": ver.id, "number": ver.number, "is_current": ver.is_current,
                    "candidate_label": ver.candidate_label, "takes": all_takes_by_version.get(ver.id, 0),
                    "ref_text": ver.ref_text, "design_description": ver.design_description,
                    "design_engine": ver.design_engine, "note": ver.note,
                    "artifacts": sorted(json.loads(ver.artifacts)),
                    "created_at": iso(ver.created_at), "selected_takes": takes_by_version.get(ver.id, 0),
                    "audio": f"/api/projects/{project_id}/voice-versions/{ver.id}/audio",
                } for ver in versions],
            })
    return {"voices": out}


def new_voice(s: Session, name: str | None, **fields) -> Voice:
    name = voice_slug(name or "")
    if s.exec(select(Voice).where(Voice.name == name)).first():
        raise HTTPException(400, f"There is already a voice called {name}.")
    voice = Voice(name=name, **fields)
    s.add(voice)
    s.flush()
    voice.folder = folder_for(voice.id, name)
    s.add(voice)
    return voice


@router.post("/voices")
def create_voice(project_id: str, body: VoiceBody):
    with open_session(project_id) as s:
        voice = new_voice(s, body.name, description=body.description, annotator_brief=body.annotator_brief,
                          notes=body.notes, ref_text=body.ref_text)
        s.commit()
        return {"id": voice.id, "name": voice.name}


# --- Rosters ----------------------------------------------------------------

class RosterBody(BaseModel):
    who: str = ""                       # "" is narration, so it travels in the body, not the path
    voice_id: int | None = None         # put this voice on the roster,
    name: str | None = None             # or make a new voice with this name for them
    copy_brief_from: int | None = None  # start the new voice's "who the character is" from this one's


def where_rule(r: VoiceRule) -> str:
    if r.scope == "global":
        return "everywhere"
    if r.scope == "file":
        return f"in {r.file}"
    if r.scope == "label":
        return f"in {r.label}"
    if r.first_line == r.last_line:
        return f"at {r.file}, line {r.first_line}"
    return f"in {r.file}, lines {r.first_line}–{r.last_line}"


@router.post("/roster")
def add_to_roster(project_id: str, body: RosterBody):
    """Give a character a voice to speak with: one that exists, or a new one
    made for them. A character's first voice becomes their voice everywhere."""
    with open_session(project_id) as s:
        if body.voice_id is not None:
            voice = found(s.get(Voice, body.voice_id), "voice")
        else:
            if not (body.name or "").strip():
                raise HTTPException(400, "Give the new voice a name.")
            brief = None
            if body.copy_brief_from is not None:
                brief = found(s.get(Voice, body.copy_brief_from), "voice").annotator_brief
            voice = new_voice(s, body.name, annotator_brief=brief)
        roster.add(s, body.who, voice.id)
        has_global = s.exec(select(VoiceRule).where(
            VoiceRule.who == body.who, VoiceRule.scope == "global")).first()
        assigned = has_global is None
        if assigned:
            s.add(VoiceRule(who=body.who, voice_id=voice.id, scope="global"))
        s.commit()
        if assigned:
            state.recompute(s)
        return {"id": voice.id, "name": voice.name, "assigned": assigned}


@router.delete("/roster")
def remove_from_roster(project_id: str, who: str, voice_id: int):
    """Take a voice off a character's roster. Refused while any of their lines
    still get it, since every voice a rule uses stays on the roster."""
    with open_session(project_id) as s:
        uses = sorted(s.exec(select(VoiceRule).where(
            VoiceRule.who == who, VoiceRule.voice_id == voice_id)).all(), key=state._rule_order)
        if uses:
            places = "; ".join(where_rule(r) for r in uses[:5])
            more = f", and {len(uses) - 5} more" if len(uses) > 5 else ""
            raise HTTPException(409, f"Their lines still use this voice ({places}{more}). "
                                     "Give those lines another voice first.")
        row = s.get(CastVoice, (who, voice_id))
        if row is not None:
            s.delete(row)
            s.commit()
    return {"ok": True}


@router.patch("/voices/{voice_id}")
def update_voice(project_id: str, voice_id: int, body: VoiceBody):
    with open_session(project_id) as s:
        voice = found(s.get(Voice, voice_id), "voice")
        data = body.model_dump(exclude_unset=True)
        if "name" in data:
            data["name"] = voice_slug(data["name"] or "")
            clash = s.exec(select(Voice).where(Voice.name == data["name"], Voice.id != voice_id)).first()
            if clash:
                raise HTTPException(400, f"There is already a voice called {data['name']}.")
        for k, v in data.items():
            setattr(voice, k, v)
        s.add(voice)
        s.commit()
        return {"id": voice.id, "name": voice.name}


@router.delete("/voices/{voice_id}")
def delete_voice(project_id: str, voice_id: int):
    with open_session(project_id) as s:
        voice = found(s.get(Voice, voice_id), "voice")
        version_ids = [v.id for v in s.exec(select(VoiceVersion).where(VoiceVersion.voice_id == voice_id)).all()]
        used = s.exec(select(func.count()).select_from(Take).where(
            Take.voice_version_id.in_(version_ids))).one() if version_ids else 0
        if used:
            raise HTTPException(400, f"{used} clips were made with this voice, so it can't be deleted. "
                                     "Remove its rules instead to stop using it.")
        for model in (CastVoice, VoiceRule, VoiceCandidate, VoiceVersion):
            for row in s.exec(select(model).where(model.voice_id == voice_id)).all():
                s.delete(row)
        s.flush()
        s.delete(voice)
        s.commit()
        state.recompute(s)
    shutil.rmtree(db.project_dir(project_id) / voice_dir(voice), ignore_errors=True)
    return {"ok": True}


# --- Candidates and versions --------------------------------------------------

def add_candidate(s: Session, project_id: str, voice: Voice, source: Path | bytes, suffix: str = ".wav",
                  **fields) -> VoiceCandidate:
    """Register a clip as a candidate for a voice, copying it into the project."""
    voice.candidates_made += 1
    cand = VoiceCandidate(voice_id=voice.id, number=voice.candidates_made, file="", **fields)
    s.add(voice)
    s.add(cand)
    s.flush()
    rel = f"{voice_dir(voice)}/candidates/c{cand.id}{suffix}"
    dest = db.project_dir(project_id) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(source, bytes):
        dest.write_bytes(source)
    else:
        shutil.copyfile(source, dest)
    cand.file = rel
    s.add(cand)
    return cand


@router.post("/voices/{voice_id}/candidates/upload")
async def upload_candidate(project_id: str, voice_id: int, request: Request,
                           filename: str = "clip.wav", ref_text: str = ""):
    """Add your own reference clip. The body is the audio file itself."""
    data = await request.body()
    try:
        info = sf.info(io.BytesIO(data))
    except Exception:
        raise HTTPException(400, "That file isn't audio this app can read. Use WAV, FLAC or OGG.")
    if not 1 <= info.duration <= 60:
        raise HTTPException(400, f"A reference clip should be a few seconds long; this one is {info.duration:.0f} s.")
    suffix = Path(filename).suffix.lower() if Path(filename).suffix.lower() in (".wav", ".flac", ".ogg") else ".wav"
    with open_session(project_id) as s:
        voice = found(s.get(Voice, voice_id), "voice")
        cand = add_candidate(s, project_id, voice, data, suffix, ref_text=ref_text.strip() or None,
                             origin="uploaded", note=f"Uploaded as {Path(filename).name}")
        s.commit()
        return candidate_json(project_id, cand, voice.name)


class CandidateBody(BaseModel):
    ref_text: str | None = None


@router.patch("/candidates/{candidate_id}")
def update_candidate(project_id: str, candidate_id: int, body: CandidateBody):
    with open_session(project_id) as s:
        cand = found(s.get(VoiceCandidate, candidate_id), "candidate")
        cand.ref_text = (body.ref_text or "").strip() or None
        s.add(cand)
        s.commit()
        return candidate_json(project_id, cand, s.get(Voice, cand.voice_id).name)


@router.delete("/candidates/{candidate_id}")
def delete_candidate(project_id: str, candidate_id: int):
    with open_session(project_id) as s:
        cand = found(s.get(VoiceCandidate, candidate_id), "candidate")
        folder = db.project_dir(project_id)
        files = ([cand.file] + [a["file"] for a in json.loads(cand.auditions)]
                 + list(json.loads(cand.artifacts or "{}").values()))
        s.delete(cand)
        s.commit()
    for f in files:
        (folder / f).unlink(missing_ok=True)
    return {"ok": True}


@router.get("/candidates/{candidate_id}/audio")
def candidate_audio(project_id: str, candidate_id: int):
    with open_session(project_id) as s:
        cand = found(s.get(VoiceCandidate, candidate_id), "candidate")
    return project_file(project_id, cand.file)


@router.get("/candidates/{candidate_id}/auditions/{line_id}")
def audition_audio(project_id: str, candidate_id: int, line_id: int):
    with open_session(project_id) as s:
        cand = found(s.get(VoiceCandidate, candidate_id), "candidate")
    clip = next((a for a in json.loads(cand.auditions) if a["line_id"] == line_id), None)
    return project_file(project_id, found(clip, "audition")["file"])


def takes_made_current(s: Session, voice_id: int) -> int:
    """Selected clips made with a voice's current version: what a new version makes out of date."""
    current = s.exec(select(VoiceVersion).where(
        VoiceVersion.voice_id == voice_id, VoiceVersion.is_current == True)).first()  # noqa: E712
    if current is None:
        return 0
    return s.exec(select(func.count()).select_from(Take).where(
        Take.status == "selected", Take.voice_version_id == current.id)).one()


def set_current(s: Session, version: VoiceVersion):
    for other in s.exec(select(VoiceVersion).where(VoiceVersion.voice_id == version.voice_id)).all():
        other.is_current = other.id == version.id
        s.add(other)


@router.get("/voices/{voice_id}/promote-preview")
def promote_preview(project_id: str, voice_id: int):
    with open_session(project_id) as s:
        found(s.get(Voice, voice_id), "voice")
        return {"takes_going_stale": takes_made_current(s, voice_id)}


@router.post("/candidates/{candidate_id}/promote")
def promote_candidate(project_id: str, candidate_id: int):
    """Make a candidate the voice's new current version."""
    folder = db.project_dir(project_id)
    with open_session(project_id) as s:
        cand = found(s.get(VoiceCandidate, candidate_id), "candidate")
        if not cand.ref_text:
            raise HTTPException(400, "Write down exactly what this clip says first. "
                                     "Cloning needs the transcript to match the clip.")
        voice = s.get(Voice, cand.voice_id)
        going_stale = takes_made_current(s, voice.id)
        number = (s.exec(select(func.max(VoiceVersion.number)).where(
            VoiceVersion.voice_id == voice.id)).one() or 0) + 1
        src = folder / cand.file
        rel = f"{voice_dir(voice)}/v{number}{src.suffix}"
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, folder / rel)
        # The candidate's speaker vector comes along, so voicing needn't make it
        # again. A copy, since deleting the version deletes its files.
        artifacts = {}
        vector = json.loads(cand.artifacts or "{}").get("xvec")
        if vector and (folder / vector).is_file():
            artifacts["xvec"] = str(PurePosixPath(rel).with_suffix("")) + ".xvec.pt"
            shutil.copyfile(folder / vector, folder / artifacts["xvec"])
        version = VoiceVersion(voice_id=voice.id, number=number, ref_clip=rel, ref_text=cand.ref_text,
                               design_description=cand.design_description, design_engine=cand.design_engine,
                               note=cand.note, candidate_id=cand.id, artifacts=json.dumps(artifacts),
                               candidate_label=candidate_label(voice.name, cand), created_at=now())
        s.add(version)
        s.flush()
        set_current(s, version)
        s.commit()
        state.recompute(s)
        return {"version_id": version.id, "number": number, "takes_gone_stale": going_stale}


@router.post("/voice-versions/{version_id}/make-current")
def make_current(project_id: str, version_id: int):
    with open_session(project_id) as s:
        version = found(s.get(VoiceVersion, version_id), "voice version")
        set_current(s, version)
        s.commit()
        state.recompute(s)
    return {"ok": True}


@router.delete("/voice-versions/{version_id}")
def delete_version(project_id: str, version_id: int):
    """Remove an earlier version that nothing was made with."""
    folder = db.project_dir(project_id)
    with open_session(project_id) as s:
        version = found(s.get(VoiceVersion, version_id), "voice version")
        if version.is_current:
            raise HTTPException(400, "This is the version in use. Choose another one first.")
        used = s.exec(select(func.count()).select_from(Take).where(Take.voice_version_id == version_id)).one()
        if used:
            raise HTTPException(400, f"{used} clips were made with this version, so it is kept "
                                     "as the record of what they were made from.")
        files = [version.ref_clip, *json.loads(version.artifacts).values()]
        s.delete(version)
        s.commit()
    for f in files:
        (folder / f).unlink(missing_ok=True)
    return {"ok": True}


@router.get("/voice-versions/{version_id}/audio")
def version_audio(project_id: str, version_id: int):
    with open_session(project_id) as s:
        version = found(s.get(VoiceVersion, version_id), "voice version")
    return project_file(project_id, version.ref_clip)
