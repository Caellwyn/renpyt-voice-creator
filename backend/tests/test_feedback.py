"""Things found in the first real use of the app."""
import numpy as np
import soundfile as sf

from conftest import wav_bytes
from voicecreator import audio, db, jobs, qa
from voicecreator.models import Job, Take, Voice, VoiceCandidate, VoiceVersion


def test_long_clips_save(tmp_path):
    """A 22-second line killed the backend: libsndfile overflows its stack when
    a long clip is written as OGG in one call."""
    sr = 24000
    t = np.arange(sr * 90) / sr
    sf.write(str(tmp_path / "long.wav"), (0.2 * np.sin(2 * np.pi * 220 * t)).astype("float32"), sr)
    info = audio.finish(tmp_path / "long.wav", tmp_path / "long.ogg", -18)
    assert info["duration"] == 90
    assert abs(sf.info(str(tmp_path / "long.ogg")).duration - 90) < 0.1


def test_candidates_are_named_and_versions_say_where_they_came_from(client):
    b = client.base
    voice = client.post(f"{b}/voices", json={"name": "mira"}).json()
    up = f"{b}/voices/{voice['id']}/candidates/upload"
    one = client.post(up, params={"ref_text": "One."}, content=wav_bytes(2)).json()
    two = client.post(up, params={"ref_text": "Two."}, content=wav_bytes(3)).json()
    assert (one["label"], two["label"]) == ("mira_1", "mira_2")

    client.post(f"{b}/candidates/{two['id']}/promote")
    client.post(f"{b}/candidates/{one['id']}/promote")
    v = client.get(f"{b}/voices").json()["voices"][0]
    assert [(x["number"], x["candidate_label"]) for x in v["versions"]] == [(2, "mira_1"), (1, "mira_2")]
    by_label = {c["label"]: c for c in v["candidates"]}
    assert (by_label["mira_1"]["is_current"], by_label["mira_1"]["used_as"]) == (True, [2])
    assert (by_label["mira_2"]["is_current"], by_label["mira_2"]["used_as"]) == (False, [1])

    # A discarded candidate's number isn't given to the next one.
    client.delete(f"{b}/candidates/{two['id']}")
    three = client.post(up, params={"ref_text": "Three."}, content=wav_bytes(2)).json()
    assert three["label"] == "mira_3"


def test_old_projects_get_candidate_numbers(client, game):
    b = client.base
    voice = client.post(f"{b}/voices", json={"name": "tomas"}).json()
    cand = client.post(f"{b}/voices/{voice['id']}/candidates/upload",
                       params={"ref_text": "Hi."}, content=wav_bytes()).json()
    client.post(f"{b}/candidates/{cand['id']}/promote")
    with db.session(game) as s:        # as a project made before numbering existed
        c, ver, v = s.get(VoiceCandidate, cand["id"]), s.get(VoiceVersion, 1), s.get(Voice, voice["id"])
        c.number, ver.candidate_id, ver.candidate_label, v.candidates_made = None, None, None, 0
        s.add_all([c, ver, v])
        s.commit()
    v = client.get(f"{b}/voices").json()["voices"][0]
    assert v["candidates"][0]["label"] == "tomas_1" and v["candidates"][0]["is_current"]
    assert v["versions"][0]["candidate_label"] == "tomas_1"


def test_earlier_versions_can_be_deleted_unless_clips_were_made_with_them(client, game):
    b = client.base
    voice = client.post(f"{b}/voices", json={"name": "girl"}).json()
    up = f"{b}/voices/{voice['id']}/candidates/upload"
    ids = []
    for n in (2, 3, 4):
        cand = client.post(up, params={"ref_text": "Hello."}, content=wav_bytes(n)).json()
        ids.append(client.post(f"{b}/candidates/{cand['id']}/promote").json()["version_id"])
    assert client.delete(f"{b}/voice-versions/{ids[2]}").status_code == 400          # the one in use
    with db.session(game) as s:
        s.add(Take(line_id=1, file="takes/x.ogg", voice_version_id=ids[0], engine="qwen_clone", text_sent="x"))
        s.commit()
    assert client.delete(f"{b}/voice-versions/{ids[0]}").status_code == 400          # clips were made with it
    assert client.delete(f"{b}/voice-versions/{ids[1]}").status_code == 200
    v = client.get(f"{b}/voices").json()["voices"][0]
    assert [(x["number"], x["takes"]) for x in v["versions"]] == [(3, 0), (1, 1)]


def test_one_line_can_be_given_its_own_voice(client):
    b = client.base
    narrator = client.post(f"{b}/voices", json={"name": "narrator"}).json()
    hero = client.post(f"{b}/voices", json={"name": "hero"}).json()
    client.post(f"{b}/rules", json={"who": "", "voice_id": narrator["id"], "scope": "global"})
    line = next(l for l in client.get(f"{b}/lines", params={"label": "home"}).json()["lines"] if l["who"] == "")
    detail = client.get(f"{b}/lines/{line['id']}").json()
    assert detail["voice_id"] == narrator["id"] and detail["own_rule"] is None

    own = {"who": "", "scope": "lines", "file": line["file"], "first_line": line["line_no"],
           "last_line": line["line_no"], "voice_id": hero["id"], "thought": True}
    client.post(f"{b}/rules", json=own)
    detail = client.get(f"{b}/lines/{line['id']}").json()
    assert (detail["voice_id"], detail["thought"]) == (hero["id"], True)
    assert detail["own_rule"]["voice_id"] == hero["id"]
    # Only that line moved.
    assert client.get(f"{b}/lines", params={"voice": str(hero["id"])}).json()["total"] == 1

    client.delete(f"{b}/rules/{detail['own_rule']['id']}")
    assert client.get(f"{b}/lines/{line['id']}").json()["voice_id"] == narrator["id"]


def test_voicing_says_how_many_lines_have_no_direction(client):
    b = client.base
    voice = client.post(f"{b}/voices", json={"name": "narrator"}).json()
    cand = client.post(f"{b}/voices/{voice['id']}/candidates/upload",
                       params={"ref_text": "Hello."}, content=wav_bytes()).json()
    client.post(f"{b}/candidates/{cand['id']}/promote")
    client.post(f"{b}/rules", json={"who": "", "voice_id": voice["id"], "scope": "global"})
    ask = {"filter": {"file": "game/script.rpy"}, "which": "todo", "dry_run": True}

    client.patch(b, json={"default_engine": "qwen_customvoice_xvec"})
    plan = client.post(f"{b}/generate", json=ask).json()["plan"]
    assert (plan["lines"], plan["uses_directions"], plan["undirected"]) == (2, True, 2)
    st = client.get(f"{b}/direction-status", params={"file": "game/script.rpy"}).json()
    assert (st["speakable"], st["directed"], st["uses_directions"]) == (3, 0, True)

    line = client.get(f"{b}/lines", params={"label": "start"}).json()["lines"][0]
    client.put(f"{b}/lines/{line['id']}/annotation", json={"emotion": "calm", "pace": "slow", "direction": "Softly."})
    assert client.post(f"{b}/generate", json=ask).json()["plan"]["undirected"] == 1
    assert client.get(f"{b}/direction-status", params={"label": "start"}).json()["directed"] == 1

    # The cloning engine ignores directions, so none are missing.
    client.patch(b, json={"default_engine": "qwen_clone"})
    plan = client.post(f"{b}/generate", json=ask).json()["plan"]
    assert (plan["uses_directions"], plan["undirected"]) == (False, 0)


def test_a_respelled_word_is_not_a_wrong_word():
    sent = "Good morning, sen say. ah me is waiting."
    written = "Good morning, Mira. Tomas is waiting."
    heard = "Good morning, Mira. Tomas is waiting."
    assert qa.word_flags(sent, heard, 0.25) != []                   # judged against the respelling alone
    assert qa.word_flags(sent, heard, 0.25, written) == []
    assert qa.word_flags(sent, "Something else entirely was said here.", 0.25, written) != []


def test_cancelling_a_running_job_says_it_will_stop(client, game):
    with db.session(game) as s:
        job = Job(type="synth", status="running", title="Voice 3 lines", message="Voiced 1 of 3 lines.")
        s.add(job)
        s.commit()
        job_id = job.id
    out = client.post(f"{client.base}/jobs/{job_id}/cancel").json()
    assert out["status"] == "running" and "Stopping" in out["message"]
    jobs._flags.pop((game, job_id), None)


def test_job_log_lines_are_timestamped(game):
    with db.session(game) as s:
        job = Job(type="synth", status="running")
        s.add(job)
        s.commit()
        job_id = job.id
    jobs.Reporter(game, job_id).log("first clip: 4.0 s of audio in 12 s")
    with db.session(game) as s:
        line = s.get(Job, job_id).log.strip()
    assert line.endswith("first clip: 4.0 s of audio in 12 s") and line[2] == ":" and line[5] == ":"


def test_lines_are_grouped_for_the_engine_within_its_memory_budget():
    from voicecreator import generation
    items = [{"text": "x" * n, "ident": str(i)} for i, n in enumerate([50, 60, 70, 80, 90, 700, 30, 300, 300, 100])]
    groups = generation.batches(items, "qwen_customvoice_xvec", 4)        # 640 characters a call
    # Similar lengths go together, since a call lasts as long as its longest line.
    assert [[i["ident"] for i in g] for g in groups] == [["6", "0", "1", "2"], ["3", "4", "9", "7"], ["8"], ["5"]]
    # One at a time keeps the script's order within each stretch of four.
    one = generation.batches(items, "qwen_customvoice_xvec", 1)
    assert [len(g) for g in one] == [1] * 10
    assert sorted(i["ident"] for g in one[:4] for i in g) == ["0", "1", "2", "3"]


def test_the_whisper_check_waits_for_a_quiet_spell(game, monkeypatch):
    """Voicing lines one after another must not swap the speech model for
    Whisper in between: the clips are held and checked together later."""
    from voicecreator import generation
    queued, armed = [], []
    monkeypatch.setattr(generation.qa, "whisper_available", lambda: True)
    monkeypatch.setattr(generation.jobs, "enqueue", lambda project, kind, params, title: queued.append(params))
    monkeypatch.setattr(generation, "_arm", lambda project, quiet: armed.append(quiet))
    cfg = {"qa": {"auto": True, "quiet_seconds": 30}}
    with db.session(game) as s:
        takes = [Take(line_id=1, file=f"takes/{n}.ogg", engine="qwen_clone", text_sent="x") for n in range(4)]
        takes[3].transcript = "x"       # checked by hand in the meantime
        job = Job(type="synth", status="running")
        s.add_all([*takes, job])
        s.commit()
        ids, job_id = [t.id for t in takes], job.id
    ctx = jobs.Reporter(game, job_id)
    generation.queue_check(ctx, game, ids[:2], cfg)
    generation.queue_check(ctx, game, ids[2:], cfg)
    assert queued == [] and armed == [30, 30]

    generation.run_check(game, 30)      # the wait ran out while a job was still going
    assert queued == [] and armed == [30, 30, 30]

    from datetime import timedelta
    from voicecreator.models import now
    with db.session(game) as s:
        job = s.get(Job, job_id)
        job.status, job.finished_at = "done", now() - timedelta(seconds=10)
        s.add(job)
        s.commit()
    generation.run_check(game, 30)      # a line was voiced 10 s ago: wait out the other 20
    assert queued == [] and round(armed[-1]) == 20

    with db.session(game) as s:
        job = s.get(Job, job_id)
        job.finished_at = now() - timedelta(seconds=40)
        s.add(job)
        s.commit()
    generation.run_check(game, 30)
    assert queued == [{"take_ids": ids[:3]}]

    generation.queue_check(ctx, game, ids[:1], {"qa": {"auto": False}})     # switched off: nothing is held
    assert len(armed) == 4


def test_a_line_voiced_by_hand_is_not_sent_to_whisper(client, monkeypatch):
    from voicecreator import generation
    b = client.base
    queued = []
    monkeypatch.setattr(generation.jobs, "enqueue",
                        lambda project, kind, params, title: queued.append(params) or Job(id=1, type=kind))
    voice = client.post(f"{b}/voices", json={"name": "narrator"}).json()
    cand = client.post(f"{b}/voices/{voice['id']}/candidates/upload", params={"ref_text": "Hi."},
                       content=wav_bytes()).json()
    client.post(f"{b}/candidates/{cand['id']}/promote")
    client.post(f"{b}/rules", json={"who": "", "scope": "global", "voice_id": voice["id"]})
    client.post(f"{b}/generate", json={"filter": {"line_ids": [1]}, "which": "all", "check": False})
    client.post(f"{b}/generate", json={"filter": {"label": "start"}, "which": "all"})
    assert [q["check"] for q in queued] == [False, True]


def test_takes_come_in_use_first_then_newest_and_can_be_deleted(client, game):
    b = client.base
    folder = db.project_dir(game)
    (folder / "takes").mkdir(exist_ok=True)
    with db.session(game) as s:
        takes = [Take(line_id=1, file=f"takes/{n}.ogg", engine="qwen_clone", text_sent="x",
                      status="selected" if n == 1 else "candidate") for n in range(4)]
        s.add_all(takes)
        s.commit()
        ids = [t.id for t in takes]
    for n in range(4):
        (folder / "takes" / f"{n}.ogg").write_bytes(b"audio")

    assert [t["id"] for t in client.get(f"{b}/lines/1").json()["takes"]] == [ids[1], ids[3], ids[2], ids[0]]

    assert client.delete(f"{b}/takes/{ids[1]}").status_code == 400       # the one in use stays
    assert client.delete(f"{b}/takes/{ids[0]}").status_code == 200
    assert not (folder / "takes" / "0.ogg").exists()
    assert client.delete(f"{b}/lines/1/takes").json()["deleted"] == 2
    assert [t["id"] for t in client.get(f"{b}/lines/1").json()["takes"]] == [ids[1]]
    assert (folder / "takes" / "1.ogg").exists() and not (folder / "takes" / "3.ogg").exists()


def test_the_director_is_told_what_a_person_wrote(client, game, monkeypatch):
    from voicecreator import annotate
    b = client.base
    client.patch(b, json={"story_brief": "A teacher wakes in a town he does not know."})
    scene = client.put(f"{b}/scenes/home", json={"context": "He has just arrived."}).json()
    assert scene["context"] == "He has just arrived." and scene["notes"] is None
    scene = client.put(f"{b}/scenes/home", json={"notes": "Play it quietly."}).json()
    assert (scene["context"], scene["notes_source"]) == ("He has just arrived.", annotate.HUMAN)
    assert client.get(b).json()["story_brief"].startswith("A teacher")

    seen = []

    def chat(cfg, system, user, schema):
        seen.append(user)
        return {"lines": []}
    monkeypatch.setattr(annotate, "chat", chat)
    monkeypatch.setattr(annotate.gpu, "release_workers", lambda: None)
    monkeypatch.setattr(annotate.gpu, "stop_ollama", lambda: [])
    monkeypatch.setattr(annotate.gpu, "snapshot", lambda: "")
    with db.session(game) as s:
        plan = annotate.plan(s, ["home"], False)
        job = Job(type="annotate", status="running")
        s.add(job)
        s.commit()
        job_id = job.id
    annotate.annotate(jobs.Reporter(game, job_id, {"plan": plan, "redo": False}))
    # Hand-written notes mean no read-through: the one request is the direction.
    assert len(seen) == 1
    for said in ("A teacher wakes in a town", "He has just arrived.", "Play it quietly."):
        assert said in seen[0]


def test_job_logs_record_how_hot_the_gpu_is(monkeypatch):
    """The laptop switched off during a long voicing run and nothing said how hot it had been."""
    from voicecreator import gpu
    monkeypatch.setattr(gpu, "status_gpu_only", lambda: {
        "name": "x", "vram_used_mb": 7782, "vram_total_mb": 8188, "utilization": 90, "power_w": 95.2, "temp_c": 84})
    monkeypatch.setattr(gpu, "ollama_loaded", lambda: [])
    assert gpu.heat() == " GPU 84 °C, 95 W, 7.6 GB."
    assert "84 °C" in gpu.snapshot()
    monkeypatch.setattr(gpu, "status_gpu_only", lambda: None)
    assert gpu.heat() == ""
