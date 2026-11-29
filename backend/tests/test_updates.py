"""Game updates, pronunciations and skip rules."""
from sqlmodel import select

from conftest import ROWS
from voicecreator import db, projects, setup, state, textrules, updates
from voicecreator.models import Line, Take, TextRule, Voice, VoiceRule, VoiceVersion


def line(s, ident):
    return s.exec(select(Line).where(Line.ident == ident)).one()


def test_edited_line_offers_its_audio_to_the_replacement(game, tmp_path):
    folder = db.project_dir(game)
    with db.session(game) as s:
        old = line(s, "home_00000004")
        (folder / "takes").mkdir(exist_ok=True)
        (folder / "takes" / "t.ogg").write_bytes(b"audio")
        s.add(Take(line_id=old.id, file="takes/t.ogg", engine="qwen_clone", text_sent=old.spoken, status="selected"))
        s.commit()

        # The update rewords one line (new ID) and deletes another outright.
        rows = [dict(r) for r in ROWS if r["ident"] not in ("home_00000004", "later_00000005")]
        rows.append({"ident": "home_0000000a", "who": "q", "raw": "About time, sleepyhead!",
                     "file": "game/script.rpy", "line_no": 31})
        counts = projects.ingest(s, rows, {})
        s.commit()
        state.recompute(s)
        assert (counts["added"], counts["removed"]) == (1, 2)

        found = updates.orphans(s)
        assert len(found) == 1                      # the deleted line had no audio, so it isn't listed
        match = found[0]["match"]
        assert match["text"] == "About time, sleepyhead!" and not match["same_words"]

        updates.carry_over(s, found[0]["line_id"], match["line_id"])
        new = s.get(Line, match["line_id"])
        # The audio moved, and honestly shows as made from the old words.
        assert new.status == "stale" and updates.orphans(s) == []


def test_unmatched_audio_is_archived_not_deleted(game):
    folder = db.project_dir(game)
    with db.session(game) as s:
        old = line(s, "later_00000005")
        (folder / "takes").mkdir(exist_ok=True)
        (folder / "takes" / "t.ogg").write_bytes(b"audio")
        s.add(Take(line_id=old.id, file="takes/t.ogg", engine="qwen_clone", text_sent=old.spoken, status="selected"))
        projects.ingest(s, [dict(r) for r in ROWS[:4]], {})
        s.commit()
        assert updates.orphans(s)[0]["match"] is None
        assert updates.archive(s, game, old.id) == 1
        assert (folder / "archive" / "takes" / "t.ogg").read_bytes() == b"audio"
        assert updates.orphans(s) == []


def test_pronunciations_and_skip_rules(game):
    with db.session(game) as s:
        s.add_all([TextRule(kind="say", pattern="time", replacement="tyme"),
                   TextRule(kind="skip", pattern=r"where am i\?")])
        s.flush()
        assert textrules.apply(s) == 3
        s.commit()
        assert line(s, "home_00000004").spoken == "About tyme!"
        assert line(s, "start_00000001").spoken == "Once upon a tyme."
        assert line(s, "home_00000003").skip_reason == "matches your skip rule where am i\\?"

        # A hand choice beats the rules, and survives the next extraction.
        forced = line(s, "home_00000003")
        forced.skip_manual, forced.skip_reason = False, None
        s.add(forced)
        projects.ingest(s, [dict(r) for r in ROWS], {})
        s.commit()
        assert line(s, "home_00000003").skip_reason is None
        assert line(s, "home_00000004").spoken == "About tyme!"


def test_changing_a_pronunciation_makes_clips_out_of_date(game):
    with db.session(game) as s:
        girl = Voice(name="girl")
        s.add(girl)
        s.flush()
        version = VoiceVersion(voice_id=girl.id, number=1, ref_clip="v1.wav", is_current=True)
        s.add_all([VoiceRule(who="q", voice_id=girl.id, scope="global"), version])
        s.flush()
        target = line(s, "home_00000004")
        s.add(Take(line_id=target.id, file="t.ogg", voice_version_id=version.id, engine="qwen_clone",
                   text_sent=target.spoken, status="selected"))
        s.commit()
        state.recompute(s)
        assert line(s, "home_00000004").status == "voiced"
        s.add(TextRule(kind="say", pattern="time", replacement="tyme"))
        s.flush()
        textrules.apply(s)
        s.commit()
        state.recompute(s)
        assert line(s, "home_00000004").status == "stale"


def test_setup_builds_each_environment_with_uv(game):
    cmds = setup.env_commands("qwen")
    assert cmds[0][:4] == ["uv", "venv", "--python", "3.12"]
    assert "torch==2.8.0+cu128" in cmds[1] and "https://download.pytorch.org/whl/cu128" in cmds[1]
    assert cmds[2][-2:] == ["qwen-tts", "soundfile"]
    assert all("--python" in c for c in cmds[1:])
    assert setup.env_commands("whisper")[1][-2:] == ["faster-whisper", "soundfile"]
    lines = setup.report(setup.check())
    assert all(l.startswith(("OK", "MISSING", "OPTIONAL")) for l in lines)
