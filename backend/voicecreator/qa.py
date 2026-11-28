"""Automatic checks on generated clips.

* Length: ported from the experiment's `generate.py check`. Speech runs at
  roughly 0.05 to 0.09 seconds per character, so a clip far outside that
  probably dropped words, rambled, or is noise.
* Silence: the clip has no sound in it.
* Words: Whisper transcribes the clip and the result is compared with the
  text that was sent. This catches dropped words, added words and garbage.

A flag is a reason to listen, not a verdict. Approving a line accepts its clip
whatever the flags say.
"""
import json
import re
from pathlib import Path

from sqlmodel import select

from . import db, gpu, jobs, settings, state
from .models import Line, Take
from .web import count

SHORT_CLIP = 0.3                    # seconds: nothing real is this short
MIN_CHARS_FOR_RATE = 15             # very short lines run long, so they aren't rate-checked
RATE = (0.03, 0.16)                 # acceptable seconds per character
WORD_KINDS = ("words",)             # flags the Whisper check owns


def length_flags(text: str, duration: float | None, silent: bool = False) -> list[dict]:
    flags = []
    if silent:
        flags.append({"kind": "silent", "detail": "The clip is silent."})
    if duration is None:
        return flags
    chars = max(len(text), 1)
    per_char = duration / chars
    if duration < SHORT_CLIP:
        flags.append({"kind": "length", "detail": f"Only {duration:.1f} s long."})
    elif chars > MIN_CHARS_FOR_RATE and per_char < RATE[0]:
        flags.append({"kind": "length", "detail": f"Too short for its words: {duration:.1f} s for {chars} characters. "
                                                  "Words may be missing."})
    elif chars > MIN_CHARS_FOR_RATE and per_char > RATE[1]:
        flags.append({"kind": "length", "detail": f"Too long for its words: {duration:.1f} s for {chars} characters. "
                                                  "It may ramble or trail off into noise."})
    return flags


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def word_error_rate(expected: list[str], heard: list[str]) -> float:
    """Edit distance between the word lists, as a share of the expected words."""
    if not expected:
        return 0.0 if not heard else 1.0
    prev = list(range(len(heard) + 1))
    for i, e in enumerate(expected, 1):
        row = [i]
        for j, h in enumerate(heard, 1):
            row.append(min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (e != h)))
        prev = row
    return prev[-1] / len(expected)


def word_flags(text: str, transcript: str, limit: float, written: str | None = None) -> list[dict]:
    """Compare what was heard with what was sent. `written` is the line as the
    script has it: a pronunciation respelling ("sen say") is heard back as the
    real word ("Sensei"), so the clip is judged against whichever is closer."""
    expected, heard = words(text), words(transcript)
    if not heard:
        return [{"kind": "words", "detail": "No words could be heard in the clip."}]
    wer = word_error_rate(expected, heard)
    if written and written != text:
        as_written = words(written)
        other = word_error_rate(as_written, heard)
        if other < wer:
            expected, wer = as_written, other
    # One or two words are often a name Whisper spells its own way; only a clip
    # that says much more than it should is suspect.
    if len(expected) <= 2:
        return ([{"kind": "words", "detail": f"Heard {len(heard)} words where {len(expected)} were expected."}]
                if len(heard) > len(expected) + 2 else [])
    if wer > limit:
        return [{"kind": "words", "detail": f"About {round(wer * 100)}% of the words don't match what was heard."}]
    return []


def whisper_available() -> bool:
    return Path(settings.env_python("whisper")).is_file()


@jobs.handler("qa")
def check(ctx: jobs.Reporter):
    """Transcribe takes and flag the ones whose words don't match."""
    project_id, ids = ctx.project_id, ctx.params["take_ids"]
    cfg = settings.load()
    ctx.step(0, len(ids), "Loading Whisper…")
    ctx.log("Before: " + gpu.snapshot())
    worker = gpu.worker("whisper", "whisper_worker.py")
    flagged = 0
    for n, take_id in enumerate(ids, 1):
        ctx.checkpoint()
        with db.session(project_id) as s:
            take = s.get(Take, take_id)
            if take is None:
                continue
            path, text = db.project_dir(project_id) / take.file, take.text_sent
            line = s.get(Line, take.line_id)
            written = line.text if line else None
        try:
            heard = worker.call("transcribe", path=str(path), model=cfg["qa"]["whisper_model"],
                                language=cfg["language"])["text"]
        except Exception as exc:
            if not worker.alive():
                raise
            ctx.update(log=f"take {take_id}: {exc}")
            continue
        new = word_flags(text, heard, cfg["qa"]["max_word_error_rate"], written)
        flagged += bool(new)
        with db.session(project_id) as s:
            take = s.get(Take, take_id)
            kept = [f for f in json.loads(take.qa_flags) if f["kind"] not in WORD_KINDS]
            take.transcript, take.qa_flags = heard, json.dumps(kept + new)
            s.add(take)
            s.commit()
            state.recompute_lines(s, [take.line_id])
            line_id = take.line_id
        ctx.changed(line_id)
        ctx.step(n, len(ids), f"Checked {n:,} of {count(len(ids), 'clip')}; {flagged} flagged.")
    ctx.update(f"Checked {count(len(ids), 'clip')}; {flagged} flagged for a listen.")


def unchecked_take_ids(s, line_ids: list[int] | None = None) -> list[int]:
    """Selected takes that Whisper hasn't heard yet."""
    q = select(Take.id).where(Take.status == "selected", Take.transcript.is_(None))
    if line_ids is not None:
        q = q.where(Take.line_id.in_(line_ids))
    return list(s.exec(q.order_by(Take.id)).all())
