"""Changing many lines at once from the Script tab."""
from conftest import wav_bytes
from voicecreator import db, state
from voicecreator.models import Line, Take, VoiceRule

from sqlmodel import select


def add_narration(game, numbers):
    """Narration lines in a scene of their own, at these line numbers."""
    with db.session(game) as s:
        for n in numbers:
            s.add(Line(ident=f"long_{n:08x}", file="game/long.rpy", line_no=n, label="long", order=1000 + n,
                       who="", raw=f"Line {n}.", text=f"Line {n}.", spoken=f"Line {n}."))
        s.commit()
        state.recompute(s)


def voices(client, *names):
    out = []
    for name in names:
        v = client.post(f"{client.base}/voices", json={"name": name}).json()
        cand = client.post(f"{client.base}/voices/{v['id']}/candidates/upload",
                           params={"ref_text": "Hi."}, content=wav_bytes()).json()
        client.post(f"{client.base}/candidates/{cand['id']}/promote")
        out.append(v["id"])
    return out


def ids_of(client, **flt):
    return client.get(f"{client.base}/line-ids", params=flt).json()["ids"]


def voice_of(client, label):
    return [l["voice_id"] for l in client.get(f"{client.base}/lines", params={"label": label}).json()["lines"]]


def test_line_ids_follow_the_filter_and_pages(client):
    b = client.base
    every = client.get(f"{b}/line-ids").json()
    assert every["total"] == 5 and len(every["ids"]) == 5
    assert ids_of(client, label="home") == [l["id"] for l in client.get(f"{b}/lines", params={"label": "home"}).json()["lines"]]
    assert client.get(f"{b}/line-ids", params={"offset": 1, "limit": 2}).json()["ids"] == every["ids"][1:3]


def test_a_stretch_of_narration_gets_another_voice_as_one_rule(client, game):
    b = client.base
    add_narration(game, range(100, 110))
    narrator, other = voices(client, "narrator", "other")
    client.post(f"{b}/rules", json={"who": "", "scope": "global", "voice_id": narrator})
    ids = ids_of(client, label="long")
    r = client.post(f"{b}/lines/bulk", json={"line_ids": ids[2:7], "action": "voice", "voice": str(other),
                                             "thought": False})
    assert r.status_code == 200 and r.json()["changed"] == 5
    assert voice_of(client, "long") == [narrator] * 2 + [other] * 5 + [narrator] * 3
    with db.session(game) as s:
        rules = s.exec(select(VoiceRule).where(VoiceRule.scope == "lines")).all()
        assert [(r.first_line, r.last_line) for r in rules] == [(102, 106)]

    # Handing back part of the stretch splits the range; the rest keeps its voice.
    client.post(f"{b}/lines/bulk", json={"line_ids": ids[4:5], "action": "voice", "voice": "cast"})
    assert voice_of(client, "long") == [narrator] * 2 + [other] * 2 + [narrator] + [other] * 2 + [narrator] * 3
    with db.session(game) as s:
        rules = s.exec(select(VoiceRule).where(VoiceRule.scope == "lines")).all()
        assert sorted((r.first_line, r.last_line) for r in rules) == [(102, 103), (105, 106)]


def test_a_selection_wins_over_a_line_given_its_own_voice_earlier(client, game):
    """A one-line rule beats a range rule, so stacking a range on top would do nothing."""
    b = client.base
    add_narration(game, range(100, 106))
    narrator, other, third = voices(client, "narrator", "other", "third")
    client.post(f"{b}/rules", json={"who": "", "scope": "global", "voice_id": narrator})
    client.post(f"{b}/rules", json={"who": "", "scope": "lines", "file": "game/long.rpy", "first_line": 103,
                                    "last_line": 103, "voice_id": third})
    ids = ids_of(client, label="long")
    client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "voice", "voice": str(other)})
    assert voice_of(client, "long") == [other] * 6
    client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "voice", "voice": "nobody"})
    assert voice_of(client, "long") == [None] * 6
    client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "voice", "voice": "cast"})
    assert voice_of(client, "long") == [narrator] * 6
    with db.session(game) as s:
        assert s.exec(select(VoiceRule).where(VoiceRule.scope == "lines")).all() == []


def test_approve_reject_and_skip_many_lines(client, game):
    b = client.base
    add_narration(game, range(100, 104))
    (narrator,) = voices(client, "narrator")
    client.post(f"{b}/rules", json={"who": "", "scope": "global", "voice_id": narrator})
    ids = ids_of(client, label="long")
    with db.session(game) as s:
        for i in ids[:3]:
            s.add(Take(line_id=i, file=f"takes/{i}.ogg", voice_version_id=1, engine="qwen_clone",
                       text_sent="x", status="selected"))
            s.add(Take(line_id=i, file=f"takes/{i}b.ogg", voice_version_id=1, engine="qwen_clone",
                       text_sent="x", status="candidate"))
        s.commit()
        state.recompute_lines(s, ids)

    r = client.post(f"{b}/lines/bulk", json={"line_ids": ids[:2], "action": "approve"}).json()
    assert r["changed"] == 2
    r = client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "reject"}).json()
    assert r["changed"] == 1 and r["left_alone"] == {"have no clip": 1, "are approved (unlock them first)": 2}
    with db.session(game) as s:
        in_use = {t.line_id: t.approved for t in s.exec(select(Take).where(Take.status == "selected")).all()}
    assert in_use == {ids[0]: True, ids[1]: True}
    statuses = [l["status"] for l in client.get(f"{b}/lines", params={"label": "long"}).json()["lines"]]
    assert statuses[2:] == ["unvoiced", "unvoiced"]

    # Everything but the clips in use goes: the alternatives and the rejected clip.
    assert client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "clear_takes"}).json()["changed"] == 4
    with db.session(game) as s:
        assert len(s.exec(select(Take)).all()) == 2
    assert client.post(f"{b}/lines/bulk", json={"line_ids": ids[2:], "action": "skip"}).json()["changed"] == 2
    statuses = [l["status"] for l in client.get(f"{b}/lines", params={"label": "long"}).json()["lines"]]
    assert statuses[2:] == ["skipped", "skipped"]
    assert client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "unskip"}).json()["changed"] == 2
    assert client.post(f"{b}/lines/bulk", json={"line_ids": ids, "action": "nonsense"}).status_code == 400


def test_an_approved_clip_stays_approved_when_the_voice_changes(client, game):
    """An approved clip that showed as out of date would be replaced by
    "Voice what's missing"."""
    b = client.base
    add_narration(game, [100])
    (narrator,) = voices(client, "narrator")
    client.post(f"{b}/rules", json={"who": "", "scope": "global", "voice_id": narrator})
    (line_id,) = ids_of(client, label="long")
    with db.session(game) as s:
        s.add(Take(line_id=line_id, file="takes/a.ogg", voice_version_id=1, engine="qwen_clone",
                   text_sent="Line 100.", status="selected", approved=True))
        s.commit()
        state.recompute_lines(s, [line_id])
    # A new version of the voice: the clip was made with the old one.
    cand = client.post(f"{b}/voices/{narrator}/candidates/upload", params={"ref_text": "Hello."},
                       content=wav_bytes()).json()
    client.post(f"{b}/candidates/{cand['id']}/promote")
    line = client.get(f"{b}/lines/{line_id}").json()
    assert line["status"] == "approved"
    assert line["takes"][0]["stale_reasons"]            # the panel still says what changed
    plan = client.post(f"{b}/generate", json={"filter": {"label": "long"}, "which": "todo", "dry_run": True}).json()["plan"]
    assert plan["lines"] == 0

    # A project saved before approval outranked it is put right when opened.
    from sqlmodel import update
    with db.session(game) as s:
        s.exec(update(Line).where(Line.id == line_id).values(status="stale"))
        s.commit()
    db.forget(game)
    assert client.get(f"{b}/lines/{line_id}").json()["status"] == "approved"


def test_voicing_can_include_steady_clips_on_lines_directed_since(client, game):
    """A clip keeps whichever engine made it, so a steady clip on a line that has
    a direction now isn't out of date. Voicing offers to redo it."""
    from voicecreator.models import Annotation
    b = client.base
    add_narration(game, [100, 101])
    (narrator,) = voices(client, "narrator")
    client.post(f"{b}/rules", json={"who": "", "scope": "global", "voice_id": narrator})
    directed, plain = ids_of(client, label="long")
    with db.session(game) as s:
        for line_id, n in ((directed, 100), (plain, 101)):
            s.add(Take(line_id=line_id, file=f"takes/{n}.ogg", voice_version_id=1, engine="qwen_clone",
                       text_sent=f"Line {n}.", status="selected"))
        s.add(Annotation(line_id=directed, direction="Whispering.", source="human", hash="h", is_current=True))
        s.commit()
        state.recompute(s)
    ask = {"filter": {"label": "long"}, "which": "todo", "dry_run": True}

    client.patch(b, json={"default_engine": "qwen_clone"})
    plan = client.post(f"{b}/generate", json=ask).json()["plan"]
    assert (plan["lines"], plan["ignoring_direction"]) == (0, 0)    # the steady engine ignores it anyway

    client.patch(b, json={"default_engine": "qwen_customvoice_xvec"})
    plan = client.post(f"{b}/generate", json=ask).json()["plan"]
    assert (plan["lines"], plan["ignoring_direction"]) == (0, 1)
    plan = client.post(f"{b}/generate", json={**ask, "include_ignoring": True}).json()["plan"]
    assert (plan["lines"], plan["including_ignoring"]) == (1, True)


def test_playing_the_lines_shown_finds_each_next_clip(client, game):
    """Play all asks for the next line with a clip, by script order, so a line
    that drops out of the filters while playing doesn't make it skip one."""
    b = client.base
    add_narration(game, [100, 101, 102, 103])
    first, second, third, fourth = ids_of(client, label="long")
    with db.session(game) as s:
        for line_id in (second, fourth):
            s.add(Take(line_id=line_id, file=f"takes/{line_id}.ogg", engine="qwen_clone",
                       text_sent="x", status="selected"))
        s.commit()
        state.recompute(s)          # no voice, so the clips show as out of date; they still play
    nxt = lambda **p: client.get(f"{b}/lines/next-clip", params={"label": "long", **p}).json()
    got = nxt()
    assert (got["line"]["id"], got["index"]) == (second, 1) and got["line"]["audio"].endswith("/audio")
    assert nxt(start=second)["line"]["id"] == second           # starting on a line with a clip plays it
    assert nxt(after=second)["line"]["id"] == fourth
    assert nxt(after=fourth)["line"] is None
    # Under a status filter, a line that changed status still marks the place.
    assert nxt(after=first, status=["stale"])["line"]["id"] == second
    assert client.get(f"{b}/lines/{first}").status_code == 200      # the per-line route still works


def test_the_whisper_check_counts_a_scene_first(client, game):
    b = client.base
    add_narration(game, [100, 101])
    first, second = ids_of(client, label="long")
    with db.session(game) as s:
        s.add(Take(line_id=first, file="takes/a.ogg", engine="qwen_clone", text_sent="x", status="selected"))
        s.add(Take(line_id=second, file="takes/b.ogg", engine="qwen_clone", text_sent="x", status="selected",
                   transcript="heard"))
        s.commit()
    got = client.post(f"{b}/qa", json={"filter": {"label": "long"}, "dry_run": True}).json()
    assert got["clips"] == 1 and got["job"] is None and "whisper" in got


def test_the_voicing_estimate_follows_how_many_lines_go_at_once():
    """Two at a time took 1.84x the audio's length on the 8 GB laptop; the
    estimate used 1.2x for any number above one."""
    from voicecreator.routes_jobs import pace_for
    assert [pace_for(n) for n in (1, 2, 3, 4, 8)] == [3.0, 1.85, 1.5, 1.2, 1.2]
