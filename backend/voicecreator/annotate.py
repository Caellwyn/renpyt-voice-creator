"""Directing scenes with a local LLM. Ported from the experiment's annotate_scene.py.

Each scene (a Ren'Py label) is read twice:

  1. Read-through: the model reads the entire scene and writes director's notes
     (the arc, what each character feels and hides, where the mood turns).
  2. Direction: lines are directed in chunks, and every chunk sees the full
     scene and the notes, so each line is directed with the whole scene in mind
     rather than inferred from the line alone.

The last few lines of the previous label are included as "previously", so a
scene split across labels still flows.

A person can tell the director more than the scene shows: what the whole story
is about (kept with the project), where this scene sits in it (kept with the
scene), and who each character is (kept with each voice). All three go into
both passes, marked as coming from the human director.

Anything a person has edited is left alone: hand-written notes are used as
they are, and hand-edited directions are never replaced.
"""
import json
import time
import re
import urllib.error
import urllib.request

from sqlmodel import Session, select

from . import db, gpu, jobs, settings, state
from .web import count
from .models import Annotation, Character, Line, Project, Scene, Voice

CHUNK = 20          # lines directed per request
PREVIOUSLY = 8      # lines carried over from the previous label
NUM_CTX = 16384
HUMAN = "edited by hand"

NOTES_SCHEMA = {
    "type": "object",
    "properties": {"notes": {"type": "string"}},
    "required": ["notes"],
}

LINES_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "text": {"type": "string"},
                    "emotion": {"type": "string"},
                    "pace": {"type": "string", "enum": ["slow", "normal", "fast"]},
                    "direction": {"type": "string"},
                },
                "required": ["n", "text", "emotion", "pace", "direction"],
            },
        }
    },
    "required": ["lines"],
}

TRUST = ("Anything marked as from the human director is fact about the story: build on it "
         "and never contradict it.")

READ_SYSTEM = (
    "You are the voice director for a visual novel. Read the whole scene below before "
    "anyone records a line. Write director's notes for the voice actors, in plain prose, "
    "at most 250 words: what happens, the emotional arc from start to finish, what each "
    "character is feeling and hiding, and the specific moments where the mood turns "
    "(quote the line). " + TRUST + " Reply with JSON only."
)

DIRECT_SYSTEM = (
    "You are the voice director for a visual novel. You have read the whole scene and "
    "written notes on it. Now direct each numbered line listed under LINES TO DIRECT, "
    "keeping the scene's arc in mind. " + TRUST + " Reply with JSON only: one entry per line, with its "
    "number as n.\n"
    "- text: the line's exact words, copied unchanged.\n"
    "- emotion: one or two words.\n"
    "- pace: slow, normal or fast. Most lines are normal.\n"
    "- direction: one short, concrete sentence a voice actor could act on."
)


class AnnotateError(RuntimeError):
    pass


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def chat(cfg: dict, system: str, user: str, schema: dict) -> dict:
    body = json.dumps({
        "model": cfg["model"], "stream": False, "think": False, "format": schema,
        "options": {"temperature": 0.3, "num_ctx": NUM_CTX},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }).encode("utf-8")
    req = urllib.request.Request(cfg["url"].rstrip("/") + "/api/chat", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=900) as resp:
            return json.loads(json.loads(resp.read())["message"]["content"])
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise AnnotateError(f"Ollama refused the request ({exc.code}): {detail}")
    except urllib.error.URLError as exc:
        raise AnnotateError(f"Ollama isn't reachable at {cfg['url']}. Is it running? ({exc.reason})")


class Cast:
    """How speakers are named to the model, and what it is told about them."""

    def __init__(self, s: Session):
        self.voices = {v.id: v for v in s.exec(select(Voice)).all()}
        self.characters = {c.who: c for c in s.exec(select(Character)).all()}

    def name(self, line: Line) -> str:
        if line.voice_id in self.voices:
            name = self.voices[line.voice_id].name.replace("_", " ").upper()
        elif line.who:
            c = self.characters.get(line.who)
            name = ((c.display_name if c else None) or line.who).upper()
        else:
            name = "NARRATION"
        return name + (" (thought)" if line.thought else "")

    def briefs(self, lines: list[Line]) -> str:
        out, seen = [], set()
        for line in lines:
            voice = self.voices.get(line.voice_id)
            if voice is None or voice.id in seen:
                continue
            seen.add(voice.id)
            brief = (voice.annotator_brief or voice.description or "").strip()
            if brief:
                out.append(f"- {voice.name.replace('_', ' ').upper()}: {brief}")
        return "\n".join(out) or "(no notes on the characters)"


def background(story: str | None, context: str | None) -> str:
    """What a person has said about the story and the scene's place in it."""
    out = ""
    if (story or "").strip():
        out += f"ABOUT THE STORY (from the human director):\n{story.strip()}\n\n"
    if (context or "").strip():
        out += f"WHERE THIS SCENE SITS IN THE STORY (from the human director):\n{context.strip()}\n\n"
    return out


def scene_lines(s: Session, label: str) -> list[Line]:
    return list(s.exec(select(Line).where(Line.label == label, Line.active == True)  # noqa: E712
                       .order_by(Line.order)).all())


def previous_tail(s: Session, lines: list[Line]) -> list[Line]:
    """The end of the label that comes just before this one in the same file."""
    first = lines[0]
    before = s.exec(select(Line).where(Line.file == first.file, Line.order < first.order,
                                       Line.active == True)  # noqa: E712
                    .order_by(Line.order.desc()).limit(PREVIOUSLY)).all()
    return [l for l in reversed(before) if l.label == before[0].label] if before else []


def script_text(lines: list[Line], numbered: dict[int, int], cast: Cast) -> str:
    out = []
    for line in lines:
        n = numbered.get(line.id)
        tag = f"[{n}] " if n else "     "
        text = line.text if not line.skip_reason else f"({line.text})"
        out.append(f"{tag}{cast.name(line)}: {text}")
    return "\n".join(out)


def to_direct(lines: list[Line], current: dict, redo: bool, chosen: set[int] | None) -> list[Line]:
    """The lines a pass directs. A whole scene: those with no direction yet, or
    with the model's when redoing. Chosen lines: each of them, since choosing
    them asks for new directions. A person's direction is never replaced."""
    if chosen is not None:
        return [l for l in lines if l.id in chosen and (l.id not in current or current[l.id].source != HUMAN)]
    return [l for l in lines if l.id not in current or (redo and current[l.id].source != HUMAN)]


def plan(s: Session, labels: list[str], redo: bool, chosen: dict[str, list[int]] | None = None) -> list[dict]:
    """For each scene, how many lines would be directed. With `chosen`, only
    those lines of each scene, and how many of them a person directed (kept)."""
    out = []
    for label in labels:
        lines = [l for l in scene_lines(s, label) if not l.skip_reason]
        current = {a.line_id: a for a in s.exec(select(Annotation).where(
            Annotation.line_id.in_([l.id for l in lines]), Annotation.is_current == True)).all()}  # noqa: E712
        picked = set(chosen[label]) if chosen is not None else None
        todo = to_direct(lines, current, redo, picked)
        scene = {"label": label, "lines": len(lines), "to_direct": len(todo)}
        if picked is not None:
            scene["line_ids"] = [l.id for l in todo]
            scene["kept"] = sum(1 for l in lines if l.id in picked and l.id in current and current[l.id].source == HUMAN)
        out.append(scene)
    return out


def set_annotation(s: Session, line: Line, emotion, pace, direction, source: str) -> Annotation:
    """Make this the line's current direction, keeping the old ones as history."""
    for old in s.exec(select(Annotation).where(Annotation.line_id == line.id,
                                               Annotation.is_current == True)).all():  # noqa: E712
        old.is_current = False
        s.add(old)
    emph = json.loads(line.emphasis)
    ann = Annotation(line_id=line.id, emotion=emotion, pace=pace, direction=direction,
                     emphasis=line.emphasis, source=source, is_current=True,
                     hash=state.annotation_hash(emotion, pace, direction, emph))
    s.add(ann)
    return ann


@jobs.handler("annotate")
def annotate(ctx: jobs.Reporter):
    project_id, p = ctx.project_id, ctx.params
    cfg = settings.load()["ollama"]
    source = f"{cfg['model']} (scene pass)"
    ctx.update("Freeing the GPU for the director model…")
    ctx.log("Before: " + gpu.snapshot())
    gpu.release_workers()
    ctx.log(f"Speech models unloaded. Directing with {cfg['model']}.")
    total = sum(sc["to_direct"] for sc in p["plan"]) or 1
    done = failed = 0
    try:
        for sc in p["plan"]:
            if sc["to_direct"] == 0:
                continue
            ctx.checkpoint()
            done, failed = _direct_scene(ctx, project_id, sc["label"], p["redo"], cfg, source, done, failed, total,
                                         chosen=sc.get("line_ids"))
    finally:
        gpu.stop_ollama()       # hand the GPU back for speech
        ctx.log("After: " + gpu.snapshot())
    summary = f"Directed {count(done, 'line')} in {count(sum(1 for sc in p['plan'] if sc['to_direct']), 'scene')}"
    if failed:
        summary += f"; {failed} got no usable answer. Run it again to retry them"
    ctx.update(summary + ".")


def _direct_scene(ctx, project_id, label, redo, cfg, source, done, failed, total, chosen=None):
    """Direct one scene: all of it, or only `chosen` lines, with the whole scene
    read either way. Chosen lines never rewrite the scene's notes."""
    with db.session(project_id) as s:
        cast = Cast(s)
        lines = scene_lines(s, label)
        speakable = [l for l in lines if not l.skip_reason]
        current = {a.line_id: a for a in s.exec(select(Annotation).where(
            Annotation.line_id.in_([l.id for l in speakable]), Annotation.is_current == True)).all()}  # noqa: E712
        todo = to_direct(speakable, current, redo, set(chosen) if chosen is not None else None)
        numbered = {l.id: i + 1 for i, l in enumerate(speakable)}
        by_number = {i + 1: l for i, l in enumerate(speakable)}
        briefs = cast.briefs(lines)
        tail = previous_tail(s, lines)
        previously = ("PREVIOUSLY (end of the previous scene):\n"
                      + "\n".join(f"     {cast.name(l)}: {l.text}" for l in tail) + "\n\n") if tail else ""
        script = script_text(lines, numbered, cast)
        emph = [f"[{numbered[l.id]}] {', '.join(json.loads(l.emphasis))}" for l in speakable
                if json.loads(l.emphasis)]
        emph_text = ("\nEMPHASISED WORDS (italic in the script):\n" + "\n".join(emph)) if emph else ""
        listing = {l.id: f"[{numbered[l.id]}] {cast.name(l)}: {l.text}" for l in todo}
        scene = s.get(Scene, label)
        notes, notes_source = scene.notes, scene.notes_source
        told = background(s.get(Project, 1).story_brief, scene.context)
    if told or notes_source == HUMAN:
        ctx.log(f"{label}: the director is given " + " and ".join(
            w for w, on in (("your account of the story", "ABOUT THE STORY" in told),
                            ("where you said this scene sits", "WHERE THIS SCENE" in told),
                            ("your own notes on the scene", notes_source == HUMAN)) if on) + ".")

    # 1. Read-through. Hand-written notes are the director's word and are kept.
    if not notes or (redo and chosen is None and notes_source != HUMAN):
        ctx.update(f"Reading the scene “{label}” ({len(lines)} lines)…")
        began = time.time()
        notes = chat(cfg, READ_SYSTEM, f"{told}CHARACTERS:\n{briefs}\n\n{previously}SCENE:\n{script}", NOTES_SCHEMA)["notes"]
        ctx.log(f"{label}: read {len(lines)} lines and wrote notes in {time.time() - began:.0f} s. {gpu.snapshot()}")
        with db.session(project_id) as s:
            scene = s.get(Scene, label)
            scene.notes, scene.notes_source = notes, cfg["model"]
            s.add(scene)
            s.commit()
        jobs.publish(project_id, {"refresh": True})

    # 2. Direction, in chunks, each with the full scene in view.
    for start in range(0, len(todo), CHUNK):
        ctx.checkpoint()
        chunk = todo[start:start + CHUNK]
        user = (f"{told}CHARACTERS:\n{briefs}\n\nDIRECTOR'S NOTES:\n{notes}\n\n"
                f"{previously}FULL SCENE:\n{script}\n{emph_text}\n\nLINES TO DIRECT:\n"
                + "\n".join(listing[l.id] for l in chunk))
        began = time.time()
        try:
            result = chat(cfg, DIRECT_SYSTEM, user, LINES_SCHEMA).get("lines", [])
        except AnnotateError:
            raise
        except Exception as exc:
            failed += len(chunk)
            ctx.update(log=f"{label}: a chunk of {len(chunk)} lines failed ({exc})")
            continue
        wanted = {numbered[l.id] for l in chunk}
        answered = []
        with db.session(project_id) as s:
            for item in result:
                line = by_number.get(item.get("n"))
                if line is None or item["n"] not in wanted or line.id in answered:
                    continue
                # A direction is only trusted if the model shows it was reading the right line.
                if words(item.get("text", "")) != words(line.text):
                    ctx.update(log=f"{label} [{item['n']}]: answer was for different words; ignored")
                    continue
                pace = item["pace"] if item.get("pace") in ("slow", "normal", "fast") else "normal"
                set_annotation(s, s.get(Line, line.id), item.get("emotion"), pace, item.get("direction"), source)
                answered.append(line.id)
            s.commit()
            state.recompute_lines(s, answered)
        done += len(answered)
        failed += len(chunk) - len(answered)
        ctx.log(f"{label}: directed {len(answered)} of {len(chunk)} lines in {time.time() - began:.0f} s.{gpu.heat()}")
        ctx.changed(*answered)
        ctx.step(done, total, f"Directed {done:,} of {total:,} lines (scene “{label}”).")
    return done, failed
