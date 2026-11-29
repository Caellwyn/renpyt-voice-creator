"""From an empty cast to assigned, versioned voices, through the API."""
from conftest import wav_bytes


def lines(client, **params):
    return client.get(f"{client.base}/lines", params=params).json()


def test_assign_voices_from_scratch(client):
    b = client.base
    assert client.get(f"{b}/voices").json()["voices"] == []
    q = next(sp for sp in client.get(f"{b}/speakers").json()["speakers"] if sp["who"] == "q")
    assert (q["display_name"], q["speakable"], q["unassigned"]) == ("???", 2, 2)

    girl = client.post(f"{b}/voices", json={"name": "The Girl"}).json()
    assert girl["name"] == "the_girl"
    assert client.post(f"{b}/voices", json={"name": "the girl"}).status_code == 400

    # A rule can be previewed before it exists.
    rule = {"who": "q", "voice_id": girl["id"], "scope": "label", "label": "home"}
    preview = client.post(f"{b}/rules/preview", json=rule).json()
    assert preview["matching"] == 1 and preview["sample"][0]["text"] == "About time!"

    client.post(f"{b}/rules", json=rule)
    assert lines(client, voice=str(girl["id"]))["total"] == 1
    labels = client.get(f"{b}/speakers/labels", params={"who": "q"}).json()["labels"]
    assert [(l["label"], l["voices"]) for l in labels] == [("home", {str(girl["id"]): 1}), ("later", {"none": 1})]

    # Posting the same target again replaces the rule instead of stacking a second one.
    hero = client.post(f"{b}/voices", json={"name": "hero"}).json()
    client.post(f"{b}/rules", json={**rule, "voice_id": hero["id"]})
    rules = client.get(f"{b}/rules").json()["rules"]
    assert len(rules) == 1 and rules[0]["voice_id"] == hero["id"] and rules[0]["matching"] == 1

    client.delete(f"{b}/rules/{rules[0]['id']}")
    assert lines(client, voice="none")["total"] == 5
    assert client.post(f"{b}/rules", json={"who": "q", "scope": "lines", "file": "game/script.rpy"}).status_code == 400


def test_candidates_and_versions(client):
    b = client.base
    voice = client.post(f"{b}/voices", json={"name": "girl", "description": "Bright."}).json()
    client.patch(f"{b}/voices/{voice['id']}", json={"notes": "Teases."})
    assert client.post(f"{b}/voices/{voice['id']}/candidates/upload", content=b"not audio").status_code == 400

    cand = client.post(f"{b}/voices/{voice['id']}/candidates/upload",
                       params={"filename": "mine.wav"}, content=wav_bytes()).json()
    assert client.get(cand["audio"]).status_code == 200
    # No transcript, no promotion: a clone needs to know what the clip says.
    assert client.post(f"{b}/candidates/{cand['id']}/promote").status_code == 400
    client.patch(f"{b}/candidates/{cand['id']}", json={"ref_text": "Hello there."})
    first = client.post(f"{b}/candidates/{cand['id']}/promote").json()
    assert (first["number"], first["takes_gone_stale"]) == (1, 0)

    second = client.post(f"{b}/voices/{voice['id']}/candidates/upload",
                         params={"ref_text": "Hello again."}, content=wav_bytes(3)).json()
    client.post(f"{b}/candidates/{second['id']}/promote")
    v = client.get(f"{b}/voices").json()["voices"][0]
    assert v["notes"] == "Teases." and len(v["candidates"]) == 2
    assert [(x["number"], x["is_current"], x["ref_text"]) for x in v["versions"]] == [
        (2, True, "Hello again."), (1, False, "Hello there.")]

    client.post(f"{b}/voice-versions/{first['version_id']}/make-current")
    v = client.get(f"{b}/voices").json()["voices"][0]
    assert [x["is_current"] for x in v["versions"]] == [False, True]

    assert client.delete(f"{b}/voices/{voice['id']}").status_code == 200
    assert client.get(f"{b}/voices").json()["voices"] == []


def test_renaming_a_voice_never_moves_or_overwrites_clips(client, game):
    """Folders were named after voices, so a new voice given a renamed voice's
    old name wrote its reference clip over the other's."""
    from voicecreator import db
    b = client.base
    folder = db.project_dir(game)

    def make_voice(name, seconds):
        v = client.post(f"{b}/voices", json={"name": name}).json()
        cand = client.post(f"{b}/voices/{v['id']}/candidates/upload", params={"ref_text": "Hi."},
                           content=wav_bytes(seconds)).json()
        client.post(f"{b}/candidates/{cand['id']}/promote")
        return v

    first = make_voice("Zoë", 2.0)
    assert first["name"] == "zoë"                                    # names keep their letters
    assert client.patch(f"{b}/voices/{first['id']}", json={"name": "zoë adult"}).json()["name"] == "zoë_adult"
    second = make_voice("Zoë", 3.0)

    clips = {}
    for v in client.get(f"{b}/voices").json()["voices"]:
        version = v["versions"][0]
        clips[v["name"]] = client.get(version["audio"]).content
    assert set(clips) == {"zoë", "zoë_adult"} and clips["zoë"] != clips["zoë_adult"]
    paths = [p.relative_to(folder).as_posix() for p in (folder / "voices").rglob("*.wav")]
    assert all(p.isascii() for p in paths) and len({p.split("/")[1] for p in paths}) == 2

    # Deleting one voice leaves the other's files alone.
    assert client.delete(f"{b}/voices/{second['id']}").status_code == 200
    (left,) = client.get(f"{b}/voices").json()["voices"]
    assert client.get(left["versions"][0]["audio"]).content == clips["zoë_adult"]


def test_voices_from_before_folders_keep_theirs(game):
    from voicecreator import db
    from voicecreator.models import Voice
    with db.session(game) as s:
        v = Voice(name="old")
        s.add(v)
        s.commit()
        assert v.folder is None
    db.forget(game)
    with db.session(game) as s:
        assert s.get(Voice, v.id).folder == "voices/old"
