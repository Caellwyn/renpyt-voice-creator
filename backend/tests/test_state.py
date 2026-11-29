"""Voice rules and the out-of-date rule, on a tiny made-up game."""
import pytest

from voicecreator import db, projects, state
from voicecreator.models import Annotation, Line, Take, Voice, VoiceRule, VoiceVersion
from sqlmodel import select

from conftest import ROWS


@pytest.fixture
def project(game):
    with db.session(game) as s:
        narrator, hero, girl = Voice(name="narrator"), Voice(name="hero"), Voice(name="girl")
        s.add_all([narrator, hero, girl])
        s.flush()
        s.add_all([
            VoiceRule(who="", voice_id=hero.id, scope="global", thought=True),
            VoiceRule(who="", voice_id=narrator.id, scope="lines", file="game/script.rpy",
                      first_line=1, last_line=20),
            VoiceRule(who="q", voice_id=girl.id, scope="label", label="home"),
            VoiceVersion(voice_id=girl.id, number=1, ref_clip="voices/girl/v1.wav", is_current=True),
        ])
        s.commit()
        state.recompute(s)
    return game


def lines(s):
    return {l.ident: l for l in s.exec(select(Line)).all()}


def test_most_specific_rule_wins(project):
    with db.session(project) as s:
        names = {v.id: v.name for v in s.exec(select(Voice)).all()}
        got = {i: (names.get(l.voice_id), l.thought) for i, l in lines(s).items()}
    assert got["start_00000001"] == ("narrator", False)     # line range beats global
    assert got["home_00000003"] == ("hero", True)           # global narration is a thought
    assert got["home_00000004"] == ("girl", False)          # label rule
    assert got["later_00000005"] == (None, False)           # q elsewhere is nobody yet


def test_statuses_and_staleness(project):
    with db.session(project) as s:
        ls = lines(s)
        assert ls["start_00000002"].status == "skipped"
        assert ls["home_00000004"].status == "unvoiced"
        line = ls["home_00000004"]
        v1 = s.exec(select(VoiceVersion)).one()
        take = Take(line_id=line.id, file="takes/x.ogg", voice_version_id=v1.id, engine="qwen_clone",
                    text_sent="About time!", status="selected")
        s.add(take)
        s.commit()
        state.recompute(s)
        assert lines(s)["home_00000004"].status == "voiced"

        # A direction doesn't matter to an engine that ignores instructions.
        s.add(Annotation(line_id=line.id, direction="Teasing.", source="test", hash="abc", is_current=True))
        s.commit()
        state.recompute(s)
        assert lines(s)["home_00000004"].status == "voiced"

        # A new voice version makes the take out of date.
        v1.is_current = False
        s.add_all([v1, VoiceVersion(voice_id=v1.voice_id, number=2, ref_clip="voices/girl/v2.wav",
                                    is_current=True)])
        s.commit()
        state.recompute(s)
        line = lines(s)["home_00000004"]
        assert line.status == "stale"
        reasons = state.stale_reasons(line, take, state.Inputs(s))
        assert [r["kind"] for r in reasons] == ["voice"]
        assert "girl v1" in reasons[0]["detail"] and "v2" in reasons[0]["detail"]


def _directed_take(s, line, instruction, engine="qwen_customvoice_xvec"):
    v1 = s.exec(select(VoiceVersion)).one()
    take = Take(line_id=line.id, file="takes/x.ogg", voice_version_id=v1.id, engine=engine,
                text_sent="About time!", instruction_sent=instruction, status="selected")
    s.add(take)
    s.commit()
    return take


def _direct(s, line, direction, pace="normal", emotion=None):
    for old in s.exec(select(Annotation).where(Annotation.line_id == line.id)).all():
        old.is_current = False
        s.add(old)
    s.add(Annotation(line_id=line.id, direction=direction, pace=pace, emotion=emotion, source="test",
                     hash=state.annotation_hash(emotion, pace, direction, []), is_current=True))
    s.commit()


def test_switching_engines_leaves_clips_as_they_are(project):
    """A clip keeps whichever engine made it: switching changes only new takes."""
    with db.session(project) as s:
        line = lines(s)["home_00000004"]
        _directed_take(s, line, None, engine="qwen_clone")
        state.recompute(s)
        assert lines(s)["home_00000004"].status == "voiced"
        project_row = s.get(projects.Project, 1)
        for engine in ("qwen_customvoice_xvec", "qwen_clone"):
            project_row.default_engine = engine
            s.add(project_row)
            s.commit()
            state.recompute(s)
            assert lines(s)["home_00000004"].status == "voiced"


def test_a_directed_clip_goes_out_of_date_only_when_what_it_heard_changes(project):
    with db.session(project) as s:
        line = lines(s)["home_00000004"]
        _direct(s, line, "Teasing.")
        _directed_take(s, line, "Teasing.")
        state.recompute(s)
        assert lines(s)["home_00000004"].status == "voiced"

        # The engine never hears emotion, so changing only that keeps the clip.
        _direct(s, line, "Teasing.", emotion="playful")
        state.recompute(s)
        assert lines(s)["home_00000004"].status == "voiced"

        # Pace is part of what it hears.
        _direct(s, line, "Teasing.", pace="slow")
        state.recompute(s)
        line = lines(s)["home_00000004"]
        assert line.status == "stale"
        take = s.exec(select(Take).where(Take.line_id == line.id)).one()
        assert [r["kind"] for r in state.stale_reasons(line, take, state.Inputs(s))] == ["annotation"]

        # A take made with what it would hear now is up to date, however it was
        # made: lab takes carry no annotation hash.
        take.instruction_sent = "Teasing. Speak at a slow pace."
        take.annotation_hash = None
        s.add(take)
        s.commit()
        state.recompute(s)
        assert lines(s)["home_00000004"].status == "voiced"


def test_a_clip_from_an_engine_the_app_no_longer_has_is_out_of_date(project):
    with db.session(project) as s:
        line = lines(s)["home_00000004"]
        take = _directed_take(s, line, None, engine="retired_engine")
        state.recompute(s)
        line = lines(s)["home_00000004"]
        assert line.status == "stale"
        assert [r["kind"] for r in state.stale_reasons(line, take, state.Inputs(s))] == ["engine"]


def test_statuses_saved_under_the_old_rule_are_put_right_on_opening(project):
    """Before, switching the engine marked the other engine's clips out of date."""
    from sqlmodel import update
    with db.session(project) as s:
        line = lines(s)["home_00000004"]
        _directed_take(s, line, None, engine="qwen_clone")
        s.exec(update(Line).where(Line.id == line.id).values(status="stale"))
        project_row = s.get(projects.Project, 1)
        project_row.state_version = 0
        s.add(project_row)
        s.commit()
    db.forget(project)
    with db.session(project) as s:
        assert lines(s)["home_00000004"].status == "voiced"
        assert s.get(projects.Project, 1).state_version == state.STATE_VERSION


def test_changed_text_is_stale_and_removed_lines_go_inactive(project):
    with db.session(project) as s:
        line = lines(s)["home_00000004"]
        v1 = s.exec(select(VoiceVersion)).one()
        s.add(Take(line_id=line.id, file="takes/x.ogg", voice_version_id=v1.id, engine="qwen_clone",
                   text_sent="About time, you!", status="selected"))
        s.commit()
        state.recompute(s)
        assert lines(s)["home_00000004"].status == "stale"

        counts = projects.ingest(s, [dict(r) for r in ROWS[:4]], {})
        s.commit()
        assert counts["removed"] == 1 and counts["added"] == 0
        assert lines(s)["later_00000005"].active is False
        assert projects.status_counts(s)["total"] == 4
