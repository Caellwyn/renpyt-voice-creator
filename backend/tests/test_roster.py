"""Rosters: the voices each character may speak with."""
from conftest import wav_bytes
from voicecreator import db, state
from voicecreator.models import CastVoice, Voice, VoiceRule

from sqlmodel import select


def speaker(client, who, **params):
    return next(sp for sp in client.get(f"{client.base}/speakers", params=params).json()["speakers"]
                if sp["who"] == who)


def test_a_characters_first_voice_becomes_their_voice_everywhere(client):
    b = client.base
    first = client.post(f"{b}/roster", json={"who": "q", "name": "Stranger"}).json()
    assert (first["name"], first["assigned"]) == ("stranger", True)
    assert speaker(client, "q")["voices"] == {str(first["id"]): 2}

    # A second voice joins the roster without taking over any lines.
    client.patch(f"{b}/voices/{first['id']}", json={"annotator_brief": "Wary, keeps to herself."})
    second = client.post(f"{b}/roster", json={"who": "q", "name": "Stranger hoarse",
                                              "copy_brief_from": first["id"]}).json()
    assert second["assigned"] is False
    q = speaker(client, "q")
    assert q["roster"] == [first["id"], second["id"]]
    assert q["voices"] == {str(first["id"]): 2}
    brief = next(v for v in client.get(f"{b}/voices").json()["voices"] if v["id"] == second["id"])
    assert brief["annotator_brief"] == "Wary, keeps to herself." and brief["cast"] == ["q"]

    # Narration ("" as the speaker) works the same way, in the body.
    narrator = client.post(f"{b}/roster", json={"who": "", "name": "narrator"}).json()
    assert narrator["assigned"] is True and speaker(client, "")["roster"] == [narrator["id"]]


def test_a_voice_stays_on_the_roster_while_lines_use_it(client):
    b = client.base
    girl = client.post(f"{b}/roster", json={"who": "q", "name": "girl"}).json()
    other = client.post(f"{b}/voices", json={"name": "other"}).json()
    client.post(f"{b}/rules", json={"who": "q", "voice_id": other["id"], "scope": "label", "label": "later"})
    assert speaker(client, "q")["roster"] == [girl["id"], other["id"]]     # a rule puts it there

    refused = client.delete(f"{b}/roster", params={"who": "q", "voice_id": other["id"]})
    assert refused.status_code == 409 and "in later" in refused.json()["detail"]
    rule = next(r for r in client.get(f"{b}/rules").json()["rules"] if r["voice_id"] == other["id"])
    client.delete(f"{b}/rules/{rule['id']}")
    assert client.delete(f"{b}/roster", params={"who": "q", "voice_id": other["id"]}).status_code == 200
    assert speaker(client, "q")["roster"] == [girl["id"]]

    # Deleting a voice takes it off every roster.
    assert client.delete(f"{b}/voices/{girl['id']}").status_code == 200
    assert speaker(client, "q")["roster"] == []


def test_choosing_a_voice_for_lines_puts_it_on_the_roster(client):
    b = client.base
    v = client.post(f"{b}/voices", json={"name": "hero"}).json()
    ids = client.get(f"{b}/line-ids", params={"who": ""}).json()["ids"]
    client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "voice", "voice": str(v["id"])})
    assert speaker(client, "")["roster"] == [v["id"]]
    # "Nobody" puts nothing on a roster.
    ids = client.get(f"{b}/line-ids", params={"who": "q"}).json()["ids"]
    client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "voice", "voice": "nobody"})
    assert speaker(client, "q")["roster"] == []


def test_rosters_are_filled_from_rules_when_a_project_opens(game):
    """Projects made before rosters existed."""
    with db.session(game) as s:
        voice = Voice(name="girl")
        s.add(voice)
        s.flush()
        s.add(VoiceRule(who="q", voice_id=voice.id, scope="global"))
        s.add(VoiceRule(who="", voice_id=None, scope="global"))
        s.commit()
        state.recompute(s)
        assert s.exec(select(CastVoice)).all() == []
    db.forget(game)
    with db.session(game) as s:
        assert [(r.who, r.voice_id) for r in s.exec(select(CastVoice)).all()] == [("q", voice.id)]


def test_the_scene_filter_counts_one_scene(client):
    q = speaker(client, "q", label="home")
    assert (q["lines"], q["speakable"]) == (1, 1)
    assert {sp["who"] for sp in client.get(f"{client.base}/speakers", params={"label": "home"}).json()["speakers"]} == {"", "q"}


def test_a_new_voice_can_be_tried_on_its_characters_lines_before_it_has_any(client, monkeypatch):
    from voicecreator import jobs
    from voicecreator.models import Job
    queued = []         # GPU jobs are captured, not run: tests must not touch the GPU or Ollama
    monkeypatch.setattr(jobs, "enqueue", lambda project_id, job_type, params, title:
                        queued.append((job_type, params)) or Job(id=0, type=job_type, title=title))
    b = client.base
    client.post(f"{b}/roster", json={"who": "q", "name": "girl"})
    hoarse = client.post(f"{b}/roster", json={"who": "q", "name": "girl hoarse"}).json()
    labels = client.get(f"{b}/voices/{hoarse['id']}/labels").json()["labels"]
    assert [l["label"] for l in labels] == ["home", "later"]
    cand = client.post(f"{b}/voices/{hoarse['id']}/candidates/upload", params={"ref_text": "Hi."},
                       content=wav_bytes()).json()
    assert client.post(f"{b}/candidates/{cand['id']}/audition", json={"label": "home"}).status_code == 200
    home_q = [l["id"] for l in client.get(f"{b}/lines", params={"label": "home", "who": "q"}).json()["lines"]]
    assert queued == [("audition", {"candidate_id": cand["id"], "line_ids": home_q})]


def test_the_speakers_of_chosen_lines(client):
    b = client.base
    ids = client.get(f"{b}/line-ids", params={"label": "home"}).json()["ids"]
    assert client.post(f"{b}/lines/speakers", json={"line_ids": ids}).json()["who"] == ["", "q"]
