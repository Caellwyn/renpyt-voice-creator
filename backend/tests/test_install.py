"""Installing into a game folder, updating, removing, and packing."""
import zipfile
from pathlib import Path

from sqlmodel import select

from conftest import wav_bytes
from voicecreator import audio, db, jobs, state
from voicecreator.models import Line, Project, Take, Voice, VoiceRule, VoiceVersion
from voicecreator.renpy import hook


class Quiet:
    def step(self, *a, **k): pass
    def update(self, *a, **k): pass


def add_take(s, folder: Path, ident: str, tmp_path) -> Take:
    line = s.exec(select(Line).where(Line.ident == ident)).one()
    raw = tmp_path / "raw.wav"
    raw.write_bytes(wav_bytes())
    rel = f"takes/{ident}/t.ogg"
    info = audio.finish(raw, folder / rel, -18.0)
    take = Take(line_id=line.id, file=rel, engine="qwen_clone", text_sent=line.spoken,
                duration=info["duration"], status="selected")
    s.add(take)
    s.commit()
    return take


def test_finish_normalises_loudness(tmp_path):
    raw = tmp_path / "raw.wav"
    raw.write_bytes(wav_bytes(2.0))
    info = audio.finish(raw, tmp_path / "out.ogg", -18.0)
    import soundfile as sf
    samples, sr = sf.read(str(tmp_path / "out.ogg"), dtype="float32")
    assert abs(audio.measure(samples, sr) - (-18.0)) < 1.0
    assert info["duration"] == 2.0 and not info["silent"]


def test_install_update_remove_and_pack(game, tmp_path):
    folder = db.project_dir(game)
    with db.session(game) as s:
        game_dir = Path(s.get(Project, 1).game_path)
        # The game already has an unrelated file in its voice folder, and its own auto-voice setting.
        (game_dir / "game" / "voice").mkdir()
        (game_dir / "game" / "voice" / "theirs.ogg").write_bytes(b"x")
        (game_dir / "game" / "options.rpy").write_text("init python:\n    config.auto_voice = 'v/{id}.ogg'\n")

        take = add_take(s, folder, "start_00000001", tmp_path)
        add_take(s, folder, "home_00000004", tmp_path)
        st = hook.status(s, game_dir, folder)
        assert st["ready"] == 2 and st["installed"] == 0 and "options.rpy" in st["warnings"][0]

        assert hook.install(s, game_dir, folder, Quiet()) == 2
        voice = game_dir / "game" / "voice"
        assert (voice / "start_00000001.ogg").is_file() and (game_dir / "game" / hook.HOOK_NAME).is_file()
        # A game that shipped without voice sets config.has_voice = False, which
        # silences every clip; the hook runs after the game's own init and turns it on.
        installed = (game_dir / "game" / hook.HOOK_NAME).read_text(encoding="utf-8")
        assert "init 999 python:" in installed and "config.has_voice = True" in installed

        # A line that loses its audio is taken out on the next install.
        take.status = "rejected"
        s.add(take)
        s.commit()
        assert hook.install(s, game_dir, folder, Quiet()) == 1
        assert not (voice / "start_00000001.ogg").exists()

        pack = folder / "exports" / "pack.zip"
        assert hook.export_pack(s, folder, pack, Quiet()) == 1
        with zipfile.ZipFile(pack) as z:
            assert sorted(z.namelist()) == [hook.PACK_README_NAME, f"game/{hook.HOOK_NAME}", "game/voice/home_00000004.ogg"]
            assert "main folder" in z.read(hook.PACK_README_NAME).decode()

        # Removing leaves the game's own file alone.
        assert hook.uninstall(game_dir) == 1
        assert sorted(p.name for p in voice.iterdir()) == ["theirs.ogg"]
        assert not (game_dir / "game" / hook.HOOK_NAME).exists()


def test_plan_synth_says_why_lines_are_left_out(game):
    from voicecreator import generation
    with db.session(game) as s:
        girl = Voice(name="girl")
        s.add(girl)
        s.flush()
        s.add(VoiceRule(who="q", voice_id=girl.id, scope="global"))
        s.commit()
        state.recompute(s)
        ids = [l.id for l in s.exec(select(Line)).all()]
        items, left = generation.plan_synth(s, ids, "qwen_clone")
        assert items == [] and left == {"skipped": 1, "no_voice": 2, "no_reference": 2, "approved": 0}
        s.add(VoiceVersion(voice_id=girl.id, number=1, ref_clip="v1.wav", ref_text="Hi.", is_current=True))
        s.commit()
        items, _ = generation.plan_synth(s, ids, "qwen_clone")
        assert [i["text"] for i in items] == ["About time!", "Who are you?"]


def test_queue_runs_jobs_in_order_and_cancels(game):
    import threading
    import time
    from voicecreator.models import Job
    seen, gate = [], threading.Event()

    @jobs.handler("test")
    def run(ctx):
        seen.append(ctx.params["n"])
        gate.wait(5)                # hold the queue until the others are lined up
        ctx.checkpoint()

    first = jobs.enqueue(game, "test", {"n": 1}, "one")
    second = jobs.enqueue(game, "test", {"n": 2}, "two")
    jobs.control(game, second.id, "cancel")     # cancelled while still waiting: never starts
    third = jobs.enqueue(game, "test", {"n": 3}, "three")
    gate.set()
    for _ in range(100):
        with db.session(game) as s:
            statuses = [s.get(Job, j.id).status for j in (first, second, third)]
        if statuses == ["done", "cancelled", "done"]:
            break
        time.sleep(0.05)
    assert statuses == ["done", "cancelled", "done"] and seen == [1, 3]


def test_jobs_say_what_they_are_about():
    """Screens find their own job by these, not by a title that a rename changes."""
    import json
    from voicecreator import jobs
    from voicecreator.models import Job
    about = lambda job_type, params: jobs.job_json(Job(id=1, type=job_type, params=json.dumps(params), title="t"))
    assert about("synth", {"line_ids": [3, 4]})["line_ids"] == [3, 4]
    assert "line_ids" not in about("synth", {"line_ids": list(range(30))})       # a whole scene's run
    assert about("lab", {"line_id": 5})["line_ids"] == [5]
    assert about("design", {"voice_id": 7, "n": 4})["voice_id"] == 7
    assert about("audition", {"candidate_id": 9, "line_ids": [1, 2, 3]})["candidate_id"] == 9
