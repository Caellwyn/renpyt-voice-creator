"""Designing and trying candidates with the engine the project voices lines with.
The speech models are replaced by a stand-in that writes short tones."""
import json
from pathlib import Path

import numpy as np
import soundfile as sf
from sqlmodel import select

from conftest import wav_bytes
from voicecreator import annotate, db, generation, gpu, jobs
from voicecreator.models import Line, Project, Voice, VoiceCandidate, VoiceVersion

DIRECTABLE, STEADY = "qwen_customvoice_xvec", "qwen_clone"


class FakeWorker:
    def __init__(self):
        self.calls = []

    def call(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd == "prepare":
            Path(kw["out"]).parent.mkdir(parents=True, exist_ok=True)
            Path(kw["out"]).write_bytes(b"vector")
            return {}
        outs = [kw["out"]] if cmd == "design" else [i["out"] for i in kw["items"]]
        for out in outs:
            t = np.arange(24000) / 24000
            sf.write(out, (0.1 * np.sin(2 * np.pi * 220 * t)).astype("float32"), 24000)
        return {"duration": 1.0} if cmd == "design" else {"clips": [{"duration": 1.0} for _ in outs]}


class Ctx(jobs.Reporter):
    def update(self, *a, **k): pass
    def checkpoint(self): pass


def setup(client, game, monkeypatch, engine):
    worker = FakeWorker()
    monkeypatch.setattr(generation, "_load", lambda ctx, engine, model=None: worker)
    monkeypatch.setattr(gpu, "heat", lambda: "")
    with db.session(game) as s:
        project = s.get(Project, 1)
        project.default_engine = engine
        s.add(project)
        s.commit()
    voice = client.post(f"{client.base}/roster", json={"who": "q", "name": "girl"}).json()
    client.patch(f"{client.base}/voices/{voice['id']}", json={"description": "Bright.", "ref_text": "Hello there."})
    return worker, voice["id"]


def candidates(game, voice_id):
    with db.session(game) as s:
        return s.exec(select(VoiceCandidate).where(VoiceCandidate.voice_id == voice_id)
                      .order_by(VoiceCandidate.id)).all()


def test_a_new_project_voices_with_the_directable_engine():
    assert Project(name="x", game_path="y").default_engine == DIRECTABLE


def test_designing_for_the_directable_engine_prepares_each_new_candidate(client, game, monkeypatch):
    worker, voice_id = setup(client, game, monkeypatch, DIRECTABLE)
    generation.design(Ctx(game, 0, {"voice_id": voice_id, "n": 2}))
    assert [c for c, _ in worker.calls] == ["design", "design", "prepare", "prepare"]   # one model swap
    assert all(json.loads(c.artifacts).get("xvec") for c in candidates(game, voice_id))


def test_designing_for_the_steady_engine_needs_no_vectors(client, game, monkeypatch):
    worker, voice_id = setup(client, game, monkeypatch, STEADY)
    generation.design(Ctx(game, 0, {"voice_id": voice_id, "n": 2}))
    assert [c for c, _ in worker.calls] == ["design", "design"]


def test_trying_every_candidate_speaks_as_voicing_would(client, game, monkeypatch):
    """With the project's engine and each line's direction, vectors made first."""
    worker, voice_id = setup(client, game, monkeypatch, DIRECTABLE)
    b = client.base
    for _ in range(2):
        client.post(f"{b}/voices/{voice_id}/candidates/upload", params={"ref_text": "Hi."}, content=wav_bytes())
    with db.session(game) as s:
        line = s.exec(select(Line).where(Line.text == "About time!")).one()
        annotate.set_annotation(s, line, None, "slow", "Teasing.", annotate.HUMAN)
        s.commit()
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda project_id, job_type, params, title:
                        queued.append(params) or jobs.Job(id=0, type=job_type, title=title))
    assert client.post(f"{b}/voices/{voice_id}/audition-all", json={"label": "home"}).status_code == 200
    generation.audition(Ctx(game, 0, queued[0]))

    assert [c for c, _ in worker.calls] == ["prepare", "prepare", "synth_batch", "synth_batch"]
    _, speak = worker.calls[2]
    assert speak["engine"] == DIRECTABLE and speak["items"][0]["voice"]["xvec"].endswith(".xvec.pt")
    assert [i["instruction"] for i in speak["items"]] == ["Teasing. Speak at a slow pace."]
    for cand in candidates(game, voice_id):
        (heard,) = json.loads(cand.auditions)
        assert heard["engine"] == DIRECTABLE and (db.project_dir(game) / heard["file"]).is_file()


def test_the_chosen_candidate_keeps_its_vector(client, game, monkeypatch):
    worker, voice_id = setup(client, game, monkeypatch, DIRECTABLE)
    generation.design(Ctx(game, 0, {"voice_id": voice_id, "n": 1}))
    (cand,) = candidates(game, voice_id)
    client.post(f"{client.base}/candidates/{cand.id}/promote")
    with db.session(game) as s:
        version = s.exec(select(VoiceVersion).where(VoiceVersion.voice_id == voice_id)).one()
        vector = json.loads(version.artifacts)["xvec"]
    assert (db.project_dir(game) / vector).read_bytes() == b"vector"
    assert vector != json.loads(cand.artifacts)["xvec"]                   # its own copy
    # Voicing then has no vector to make.
    assert generation._ensure_xvec(None, worker, game, version.id).endswith(".xvec.pt")
    assert [c for c, _ in worker.calls].count("prepare") == 1


def test_trying_every_candidate_needs_their_words(client, game, monkeypatch):
    _, voice_id = setup(client, game, monkeypatch, DIRECTABLE)
    client.post(f"{client.base}/voices/{voice_id}/candidates/upload", content=wav_bytes())
    with db.session(game) as s:
        assert s.get(Voice, voice_id) is not None
    assert client.post(f"{client.base}/voices/{voice_id}/audition-all", json={"label": "home"}).status_code == 400
