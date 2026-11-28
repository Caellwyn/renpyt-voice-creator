"""The automatic checks, and how a flag shows in a line's status."""
import json

from sqlmodel import select

from voicecreator import db, qa, state
from voicecreator.models import Line, Take, Voice, VoiceRule, VoiceVersion


def kinds(flags):
    return [f["kind"] for f in flags]


def test_length_flags():
    text = "I think there are more pressing matters at hand."      # 48 characters
    assert qa.length_flags(text, 3.2) == []
    assert kinds(qa.length_flags(text, 0.9)) == ["length"]          # words dropped
    assert kinds(qa.length_flags(text, 9.5)) == ["length"]          # rambling
    assert kinds(qa.length_flags("Hah...", 0.1)) == ["length"]
    assert qa.length_flags("Hah...", 1.4) == []                     # short lines may run long
    assert kinds(qa.length_flags(text, 3.0, silent=True)) == ["silent"]


def test_word_error_rate():
    ref = qa.words("How can you just forget that we've been living together?")
    assert qa.word_error_rate(ref, ref) == 0
    assert qa.word_error_rate(ref, ref[:-3]) == 0.3
    assert qa.word_error_rate([], []) == 0


def test_word_flags():
    text = "How can you just forget that we've been living together for years?"
    assert qa.word_flags(text, "How can you just forget that we've been living together for years.", 0.25) == []
    assert qa.word_flags(text, "How can you just forget that we have been living together for years", 0.25) == []
    assert kinds(qa.word_flags(text, "How can you just forget", 0.25)) == ["words"]
    assert kinds(qa.word_flags(text, "", 0.25)) == ["words"]
    # A name Whisper spells differently isn't a fault; saying far too much is.
    assert qa.word_flags("Sensei...", "Sensay.", 0.25) == []
    assert kinds(qa.word_flags("Sensei...", "Sensei, I really think you should wake up now", 0.25)) == ["words"]


def test_flagged_status_and_approval(game):
    with db.session(game) as s:
        girl = Voice(name="girl")
        s.add(girl)
        s.flush()
        s.add_all([VoiceRule(who="q", voice_id=girl.id, scope="global"),
                   VoiceVersion(voice_id=girl.id, number=1, ref_clip="v1.wav", is_current=True)])
        s.commit()
        state.recompute(s)
        line = s.exec(select(Line).where(Line.ident == "home_00000004")).one()
        version = s.exec(select(VoiceVersion)).one()
        take = Take(line_id=line.id, file="t.ogg", voice_version_id=version.id, engine="qwen_clone",
                    text_sent=line.spoken, status="selected",
                    qa_flags=json.dumps([{"kind": "length", "detail": "Only 0.1 s long."}]))
        s.add(take)
        s.commit()
        state.recompute_lines(s, [line.id])
        assert s.get(Line, line.id).status == "flagged"
        # Approving accepts the clip whatever the checks said.
        take.approved = True
        s.add(take)
        s.commit()
        state.recompute_lines(s, [line.id])
        assert s.get(Line, line.id).status == "approved"
        assert qa.unchecked_take_ids(s) == [take.id]
