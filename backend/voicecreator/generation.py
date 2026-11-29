"""The GPU jobs that make audio: designing candidate voices, auditioning a
candidate on real lines, and voicing script lines."""
import json
import threading
import time
from datetime import timezone
from pathlib import Path

from sqlalchemy import func
from sqlmodel import Session, select

from . import audio, db, gpu, jobs, qa, settings, state
from .web import count
from .engines.registry import ENGINES, uses_instructions
from .routes_cast import add_candidate
from .models import Job, Line, Project, Take, Voice, VoiceCandidate, VoiceVersion, now

DESIGN_ENGINE = "qwen_clone"        # the engine whose environment holds the design model
XVEC_ENGINE = "qwen_customvoice_xvec"   # speaks with a speaker vector taken from the reference clip


def _tmp(project_id: str, name: str) -> Path:
    folder = db.project_dir(project_id) / "tmp"
    folder.mkdir(exist_ok=True)
    return folder / name


def _eta(started: float, done: int, total: int) -> str:
    if done == 0 or done >= total:
        return ""
    left = (time.time() - started) / done * (total - done)
    return f", about {left / 60:.0f} min left" if left >= 90 else f", about {max(left, 1):.0f} s left"


@jobs.handler("design")
def design(ctx: jobs.Reporter):
    """Make N candidate reference clips for a voice from its description."""
    project_id, p = ctx.project_id, ctx.params
    cfg = settings.load()
    with db.session(project_id) as s:
        voice = s.get(Voice, p["voice_id"])
        description, ref_text, name = voice.description, voice.ref_text, voice.name
    if not (description or "").strip() or not (ref_text or "").strip():
        raise ValueError("Describe how the voice sounds and give it a reference sentence first.")
    design_model = ENGINES[DESIGN_ENGINE]["design_model"]
    ctx.step(0, p["n"], _starting(DESIGN_ENGINE, "the voice design model", design_model))
    worker = _load(ctx, DESIGN_ENGINE, design_model)
    started = time.time()
    made_ids = []
    for k in range(p["n"]):
        ctx.checkpoint()
        raw = _tmp(project_id, f"design_{ctx.job_id}_{k}.wav")
        clip_started = time.time()
        made = worker.call("design", description=description, text=ref_text, language=cfg["language"], out=str(raw))
        with db.session(project_id) as s:
            cand = add_candidate(s, project_id, s.get(Voice, p["voice_id"]), raw, ref_text=ref_text,
                                 design_description=description, origin="designed",
                                 design_engine=ENGINES[DESIGN_ENGINE]["design_model"])
            s.commit()
            made_ids.append(cand.id)
            ctx.log(f"{name}_{cand.number}: {_pace(made, clip_started)}")
        raw.unlink(missing_ok=True)
        ctx.step(k + 1, p["n"], f"Designed {k + 1} of {count(p['n'], 'candidate')} for {name}{_eta(started, k + 1, p['n'])}.")
        jobs.publish(project_id, {"refresh": True})
    # The directable engine speaks with a vector taken from each clip by another
    # model. Making them all now is one model swap; making each when its
    # candidate is first tried would be two swaps per candidate.
    if made_ids and _project_engine(project_id) == XVEC_ENGINE:
        ctx.update("Preparing the new candidates to speak with the directable voice…")
        for cand_id in made_ids:
            ctx.checkpoint()
            _ensure_candidate_xvec(worker, project_id, cand_id)
        ctx.log(f"Speaker vectors made for {count(len(made_ids), 'candidate')}, so trying them starts straight away.")
    ctx.update(f"Designed {count(p['n'], 'candidate')} for {name}.")


def _project_engine(project_id: str) -> str:
    with db.session(project_id) as s:
        return s.get(Project, 1).default_engine


def _starting(engine: str, what: str, model: str | None = None) -> str:
    """What a job says first. A model stays on the GPU until a different one is
    needed, so most jobs have nothing to load."""
    if gpu.has_loaded(model or ENGINES[engine]["model"]):
        return f"{what[0].upper()}{what[1:]} is still loaded; starting…"
    return f"Loading {what}…"


def _load(ctx, engine: str, model: str | None = None):
    """The engine's worker with the GPU handed over, and the hand-over logged."""
    ctx.log("Before: " + gpu.snapshot())
    kept = gpu.has_loaded(model or ENGINES[engine]["model"])
    started = time.time()
    worker = gpu.worker_for(engine)
    ctx.log("The model is still loaded from the last job." if kept else
            f"GPU cleared for this job in {time.time() - started:.0f} s. The model loads with the first clip.")
    return worker


def _pace(made: dict, started: float) -> str:
    """How long a clip took for its length, with model loading counted apart."""
    loading = made.get("load_seconds", 0)
    took = max(time.time() - started - loading, 0.1)
    length = made.get("duration", 0)
    text = f"{length:.1f} s of audio in {took:.0f} s ({took / length:.1f}x its length)" if length else f"made in {took:.0f} s"
    return text + (f", after {loading:.0f} s loading the model" if loading else "")


def _voice_args(project_id: str, key: str, ref_clip: str, ref_text: str | None) -> dict:
    return {"key": key, "ref_clip": str(db.project_dir(project_id) / ref_clip), "ref_text": ref_text, "xvec": None}


def _ensure_xvec(ctx, worker, project_id: str, version_id: int) -> str:
    """The speaker vector for a voice version, extracting it the first time."""
    folder = db.project_dir(project_id)
    with db.session(project_id) as s:
        version = s.get(VoiceVersion, version_id)
        artifacts = json.loads(version.artifacts)
        if artifacts.get("xvec") and (folder / artifacts["xvec"]).is_file():
            return str(folder / artifacts["xvec"])
        rel = str(Path(version.ref_clip).with_suffix("")) + ".xvec.pt"
        ctx.update("Preparing a speaker vector from the reference clip…")
        worker.call("prepare", engine="qwen_customvoice_xvec", ref_clip=str(folder / version.ref_clip),
                    out=str(folder / rel))
        artifacts["xvec"] = Path(rel).as_posix()
        version.artifacts = json.dumps(artifacts)
        s.add(version)
        s.commit()
        return str(folder / rel)


def _ensure_candidate_xvec(worker, project_id: str, candidate_id: int) -> str:
    """A candidate's speaker vector, extracted the first time."""
    folder = db.project_dir(project_id)
    with db.session(project_id) as s:
        cand = s.get(VoiceCandidate, candidate_id)
        artifacts = json.loads(cand.artifacts or "{}")
        if artifacts.get("xvec") and (folder / artifacts["xvec"]).is_file():
            return str(folder / artifacts["xvec"])
        rel = Path(cand.file).with_suffix("").as_posix() + ".xvec.pt"
        source = folder / cand.file
    worker.call("prepare", engine=XVEC_ENGINE, ref_clip=str(source), out=str(folder / rel))
    with db.session(project_id) as s:
        cand = s.get(VoiceCandidate, candidate_id)
        artifacts = json.loads(cand.artifacts or "{}")
        artifacts["xvec"] = rel
        cand.artifacts = json.dumps(artifacts)
        s.add(cand)
        s.commit()
    return str(folder / rel)


@jobs.handler("audition")
def audition(ctx: jobs.Reporter):
    """Speak a few real script lines with candidate clips, so they can be judged
    in context: one candidate, or several on the same lines. They speak with
    the engine the project voices lines with, and each line's direction, so
    what you hear is what voicing would give."""
    project_id, p = ctx.project_id, ctx.params
    cfg = settings.load()
    with db.session(project_id) as s:
        engine = s.get(Project, 1).default_engine
        follows = uses_instructions(engine)
        lines = [(l.id, state.effective_spoken(l),
                  state.instruction_for(state.current_annotation(s, l.id)) if follows else None)
                 for l in s.exec(select(Line).where(Line.id.in_(p["line_ids"])).order_by(Line.order)).all()]
        cands = []
        for cand_id in p.get("candidate_ids") or [p["candidate_id"]]:
            cand = s.get(VoiceCandidate, cand_id)
            if cand is not None and cand.ref_text:
                cands.append((cand.id, cand.file, cand.ref_text,
                              f"{s.get(Voice, cand.voice_id).name}_{cand.number or cand.id}"))
    if not cands:
        raise ValueError("Write down what the candidate clip says first.")
    total = len(cands) * len(lines)
    ctx.step(0, total, _starting(engine, ENGINES[engine]["label"]))
    worker = _load(ctx, engine)
    vectors = {}
    if engine == XVEC_ENGINE:
        # Every vector first, so the models swap once rather than for each candidate.
        for cand_id, *_ in cands:
            ctx.checkpoint()
            vectors[cand_id] = _ensure_candidate_xvec(worker, project_id, cand_id)
    done = 0
    for cand_id, file, ref_text, label in cands:
        ctx.checkpoint()
        voice_args = {**_voice_args(project_id, f"c{cand_id}", file, ref_text), "xvec": vectors.get(cand_id)}
        items = [{"voice": voice_args, "text": text, "instruction": instruction,
                  "out": str(_tmp(project_id, f"audition_{ctx.job_id}_{cand_id}_{line_id}.wav"))}
                 for line_id, text, instruction in lines]
        started = time.time()
        made = worker.call("synth_batch", engine=engine, language=cfg["language"], items=items)
        seconds = sum(c.get("duration", 0) for c in made["clips"])
        ctx.log(f"{label}: {count(len(items), 'line')}, {_pace({**made, 'duration': seconds}, started)}.{gpu.heat()}")
        base = str(Path(file).with_suffix(""))
        for (line_id, text, _), item in zip(lines, items):
            raw = Path(item["out"])
            rel = f"{base}_line{line_id}.ogg"
            info = audio.finish(raw, db.project_dir(project_id) / rel, cfg["audio"]["target_lufs"])
            raw.unlink(missing_ok=True)
            with db.session(project_id) as s:
                cand = s.get(VoiceCandidate, cand_id)
                kept = [a for a in json.loads(cand.auditions) if a["line_id"] != line_id]
                cand.auditions = json.dumps(kept + [{"line_id": line_id, "text": text, "file": rel,
                                                     "duration": info["duration"], "engine": engine}])
                s.add(cand)
                s.commit()
            done += 1
        ctx.step(done, total, f"Tried {done} of {count(total, 'line')}.")
        jobs.publish(project_id, {"refresh": True})


def plan_synth(s: Session, line_ids: list[int], engine: str) -> tuple[list[dict], dict]:
    """Work out what to send for each line. Returns the work items and counts of
    lines left out, by reason."""
    inputs = state.Inputs(s)
    items, left_out = [], {"skipped": 0, "no_voice": 0, "no_reference": 0, "approved": 0}
    for line in s.exec(select(Line).where(Line.id.in_(line_ids)).order_by(Line.order)).all():
        if line.skip_reason or not line.active:
            left_out["skipped"] += 1
            continue
        if line.voice_id is None:
            left_out["no_voice"] += 1
            continue
        version = inputs.current.get(line.voice_id)
        if version is None:
            left_out["no_reference"] += 1
            continue
        if line.status == "approved":
            left_out["approved"] += 1
            continue
        annotation = state.current_annotation(s, line.id) if uses_instructions(engine) else None
        items.append({"line_id": line.id, "ident": line.ident, "text": state.effective_spoken(line),
                      "version_id": version.id, "ref_clip": version.ref_clip, "ref_text": version.ref_text,
                      "instruction": state.instruction_for(annotation),
                      "annotation_hash": annotation.hash if annotation else None})
    return items, left_out


def _call_args(ctx, worker, project_id: str, item: dict, engine: str) -> dict:
    """What the worker is sent for one line."""
    voice_args = _voice_args(project_id, f"v{item['version_id']}", item["ref_clip"], item["ref_text"])
    if engine == "qwen_customvoice_xvec":
        voice_args["xvec"] = _ensure_xvec(ctx, worker, project_id, item["version_id"])
    raw = _tmp(project_id, f"take_{ctx.job_id}_{item['line_id']}.wav")
    return {"voice": voice_args, "text": item["text"], "instruction": item["instruction"], "out": str(raw)}


def _record_take(ctx, project_id: str, item: dict, raw: Path, engine: str, cfg: dict, select_it: bool,
                 source: str | None) -> int:
    """Finish a clip the engine wrote and record it as a take of its line."""
    with db.session(project_id) as s:
        take = Take(line_id=item["line_id"], file="", voice_version_id=item["version_id"], engine=engine,
                    model=ENGINES[engine]["model"], text_sent=item["text"],
                    instruction_sent=item["instruction"], annotation_hash=item["annotation_hash"],
                    status="candidate", source=source, created_at=now(),
                    lab=json.dumps(item["lab"]) if item.get("lab") else None)
        s.add(take)
        s.flush()
        rel = f"takes/{item['ident']}/t{take.id}.ogg"
        info = audio.finish(raw, db.project_dir(project_id) / rel, cfg["audio"]["target_lufs"])
        take.file, take.duration, take.loudness = rel, info["duration"], info["loudness_before"]
        take.qa_flags = json.dumps(qa.length_flags(item["text"], info["duration"], info["silent"]))
        if select_it:
            select_take(s, take)
        s.add(take)
        s.commit()
        state.recompute_lines(s, [item["line_id"]])
        take_id = take.id
    raw.unlink(missing_ok=True)
    ctx.changed(item["line_id"])
    return take_id


def make_take(ctx, worker, project_id: str, item: dict, engine: str, cfg: dict, select_it: bool = True,
              source: str | None = None) -> int:
    """Generate one clip for one line and record it as a take. Returns the take's ID."""
    return make_takes(ctx, worker, project_id, [item], engine, cfg, select_it, source)[0]


def make_takes(ctx, worker, project_id: str, items: list[dict], engine: str, cfg: dict, select_it: bool = True,
               source: str | None = None) -> list[int]:
    """Generate clips for several lines in one call to the engine, and record each as a take."""
    calls = [_call_args(ctx, worker, project_id, item, engine) for item in items]
    started = time.time()
    made = worker.call("synth_batch", engine=engine, language=cfg["language"], items=calls)
    seconds = sum(c.get("duration", 0) for c in made["clips"])
    directed = sum(1 for i in items if i["instruction"])
    what = (f"{items[0]['ident']} ({len(items[0]['text'])} characters{', directed' if directed else ''})"
            if len(items) == 1 else
            f"{len(items)} lines together, {items[0]['ident']} to {items[-1]['ident']} "
            f"({sum(len(i['text']) for i in items)} characters, {directed} directed)")
    ctx.log(f"{what}: {_pace({**made, 'duration': seconds}, started)}.{gpu.heat()}")
    return [_record_take(ctx, project_id, item, Path(call["out"]), engine, cfg, select_it, source)
            for item, call in zip(items, calls)]


def batches(items: list[dict], engine: str, at_once: int) -> list[list[dict]]:
    """Split lines into groups the engine takes in one call: at most `at_once`
    lines and no more text than the engine's memory budget. A line longer than
    the budget goes alone.

    A call lasts as long as its longest line, so lines of similar length are
    put together. That is done a stretch of the script at a time, so a scene
    still fills in roughly in order and a cancelled job leaves few gaps."""
    at_once = max(at_once, 1)
    budget = ENGINES[engine].get("batch_chars", 0)
    stretch = at_once * 4
    out: list[list[dict]] = []
    for start in range(0, len(items), stretch):
        group: list[dict] = []
        for item in sorted(items[start:start + stretch], key=lambda i: len(i["text"])):
            if group and (len(group) >= at_once or sum(len(i["text"]) for i in group) + len(item["text"]) > budget):
                out.append(group)
                group = []
            group.append(item)
        if group:
            out.append(group)
    return out


def select_take(s: Session, take: Take):
    """Make a take the one its line uses. The one it replaces is kept as an alternative."""
    for other in s.exec(select(Take).where(Take.line_id == take.line_id, Take.status == "selected")).all():
        if other.id != take.id:
            other.status, other.approved = "candidate", False
            s.add(other)
    take.status = "selected"
    s.add(take)


@jobs.handler("synth")
def synth(ctx: jobs.Reporter):
    """Voice a set of lines, each with its voice's current version."""
    project_id, p = ctx.project_id, ctx.params
    cfg = settings.load()
    with db.session(project_id) as s:
        engine = p.get("engine") or s.get(Project, 1).default_engine
        items, left_out = plan_synth(s, p["line_ids"], engine)
    notes = [f"{n} {why.replace('_', ' ')}" for why, n in left_out.items() if n]
    if not items:
        raise ValueError("None of these lines can be voiced yet"
                         + (f" ({', '.join(notes)})." if notes else "."))
    total = len(items)
    ctx.step(0, total, _starting(engine, ENGINES[engine]["label"]))
    worker = _load(ctx, engine)
    started, failed, made, n = time.time(), 0, [], 0
    groups = batches(items, engine, int(cfg["generation"]["lines_at_once"]))
    for k, group in enumerate(groups, 1):
        ctx.checkpoint()
        try:
            made += make_takes(ctx, worker, project_id, group, engine, cfg)
        except Exception as exc:
            if not worker.alive():
                raise
            if len(group) > 1:
                ctx.log(f"Those {len(group)} lines failed together ({exc}); trying them one at a time.")
            # One line that can't be said shouldn't cost the lines beside it.
            for item in group if len(group) > 1 else []:
                try:
                    made.append(make_take(ctx, worker, project_id, item, engine, cfg))
                except Exception as one:
                    if not worker.alive():
                        raise
                    failed += 1
                    ctx.log(f"{item['ident']} FAILED: {one}")
            if len(group) == 1:
                failed += 1
                ctx.log(f"{group[0]['ident']} FAILED: {exc}")
        n += len(group)
        if k % 5 == 0:
            ctx.log(gpu.snapshot())
        ctx.step(n, total, f"Voiced {n - failed} of {total} lines{_eta(started, n, total)}.")
    summary = f"Voiced {count(total - failed, 'line')}"
    if failed:
        summary += f"; {failed} failed (see the log)"
    if notes:
        summary += f". Left out: {', '.join(notes)}"
    if failed == total:
        raise RuntimeError(summary + ".")      # nothing was made: say so, rather than "done"
    ctx.update(summary + ".")
    if p.get("check", True):
        queue_check(ctx, project_id, made, cfg)
    else:
        ctx.log("Voiced by hand, so there is no automatic Whisper check. The Script tab's Voice step can check it.")


SPEECH_JOBS = ("synth", "lab", "design", "audition")
_to_check: dict[str, list[int]] = {}        # project -> clips waiting for the Whisper check
_timers: dict[str, threading.Timer] = {}    # project -> the wait for a quiet spell


def forget_project(project_id: str):
    """Drop a project's pending Whisper check, before the project is deleted."""
    with _check_lock:
        timer = _timers.pop(project_id, None)
        _to_check.pop(project_id, None)
    if timer:
        timer.cancel()
_check_lock = threading.Lock()


def queue_check(ctx, project_id: str, made: list[int], cfg: dict):
    """Have Whisper listen to the new clips later, if that is switched on and set up.

    Checking means swapping the speech model for Whisper, and the next line
    voiced then waits for the speech model to load again. So the clips are
    held, the speech model stays where it is, and one check covers them all
    once no speech work has been asked for for a while."""
    if not made or not cfg["qa"].get("auto", False) or not qa.whisper_available():
        return
    quiet = float(cfg["qa"].get("quiet_seconds", 90))
    with _check_lock:
        waiting = _to_check.setdefault(project_id, [])
        waiting += made
        n = len(waiting)
    ctx.log(f"The speech model stays loaded. Whisper will check {count(n, 'new clip')} "
            f"after {quiet:.0f} s with no more voicing.")
    _arm(project_id, quiet)


def _arm(project_id: str, quiet: float):
    """Start the wait again from now."""
    timer = threading.Timer(max(quiet, 5), run_check, args=(project_id, quiet))
    timer.daemon = True
    with _check_lock:
        old = _timers.pop(project_id, None)
        if old is not None:
            old.cancel()
        _timers[project_id] = timer
    timer.start()


def run_check(project_id: str, quiet: float = 90):
    """Queue the Whisper check of the held clips, unless speech work is waiting
    or running, in which case wait again."""
    with db.session(project_id) as s:
        busy = s.exec(select(Job).where(Job.status.in_(jobs.ACTIVE), Job.type.in_(SPEECH_JOBS))).first()
        last = s.exec(select(func.max(Job.finished_at)).where(Job.type.in_(SPEECH_JOBS))).one()
    # The quiet spell runs from the last speech job of any kind, so trying
    # single lines again after a big run keeps the speech model in place.
    since = (now() - last.replace(tzinfo=timezone.utc)).total_seconds() if last else quiet
    if busy is not None or since < quiet - 1:
        _arm(project_id, quiet if busy is not None else quiet - since)
        return None
    with _check_lock:
        ids = _to_check.pop(project_id, [])
        _timers.pop(project_id, None)
    with db.session(project_id) as s:       # some may have been deleted or checked by hand since
        ids = list(s.exec(select(Take.id).where(Take.id.in_(ids), Take.transcript.is_(None)).order_by(Take.id)).all())
    if not ids:
        return None
    return jobs.enqueue(project_id, "qa", {"take_ids": ids}, f"Check {count(len(ids), 'new clip')}")


@jobs.handler("lab")
def lab(ctx: jobs.Reporter):
    """Make a few takes of one line with hand-picked settings, to compare side by side.
    They are kept as alternatives; the line's chosen clip is not touched."""
    project_id, p = ctx.project_id, ctx.params
    cfg = settings.load()
    with db.session(project_id) as s:
        line = s.get(Line, p["line_id"])
        version = s.get(VoiceVersion, p["version_id"])
        follows = uses_instructions(p["engine"])
        direction, pace = (p.get("direction") or "").strip(), p.get("pace") or "normal"
        item = {"line_id": line.id, "ident": line.ident, "text": p["text"], "version_id": version.id,
                "ref_clip": version.ref_clip, "ref_text": version.ref_text,
                "instruction": state.compose_instruction(direction, pace) if follows else None,
                "annotation_hash": None,
                "lab": {"text": p["text"], "direction": direction if follows else "",
                        "pace": pace if follows else "normal", "engine": p["engine"], "version_id": version.id}}
    n = p.get("count", 1)
    ctx.step(0, n, _starting(p["engine"], ENGINES[p["engine"]]["label"]))
    worker = _load(ctx, p["engine"])
    for k in range(n):
        ctx.checkpoint()
        make_take(ctx, worker, project_id, item, p["engine"], cfg, select_it=False, source="lab")
        ctx.step(k + 1, n, f"Made {k + 1} of {count(n, 'take')}.")
