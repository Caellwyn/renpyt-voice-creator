"""Using a take: which words and direction come with it."""
import json

from sqlmodel import select

from test_bulk import add_narration, ids_of, voices
from voicecreator import annotate, db, jobs, state
from voicecreator.models import Annotation, Line, Take

DIRECTABLE = "qwen_customvoice_xvec"


def setup_line(client, game):
    b = client.base
    add_narration(game, [100])
    (narrator,) = voices(client, "narrator")
    client.post(f"{b}/rules", json={"who": "", "scope": "global", "voice_id": narrator})
    client.patch(b, json={"default_engine": DIRECTABLE})
    (line_id,) = ids_of(client, label="long")
    return line_id


def direct(s, line_id, direction, pace="normal", source="qwen3.5:9b (scene pass)"):
    return annotate.set_annotation(s, s.get(Line, line_id), None, pace, direction, source)


def add_take(s, line_id, instruction, text="Line 100.", status="candidate", lab=None):
    take = Take(line_id=line_id, file="takes/x.ogg", voice_version_id=1, engine=DIRECTABLE, text_sent=text,
                instruction_sent=instruction, status=status, source="lab" if lab else None,
                lab=json.dumps(lab) if lab else None)
    s.add(take)
    s.commit()
    return take.id


def current(s, line_id):
    return state.current_annotation(s, line_id)


def use(client, take_id):
    assert client.post(f"{client.base}/takes/{take_id}/promote", json={"keep_settings": True}).status_code == 200


def test_a_lab_take_brings_its_words_direction_and_pace(client, game):
    """The Lab used to send the direction without its pace, and using the take
    saved it as a hand-written direction at normal pace."""
    line_id = setup_line(client, game)
    with db.session(game) as s:
        direct(s, line_id, "Calmly.")
        tried = add_take(s, line_id, "Whispering. Speak at a slow pace.", text="Line one hundred.",
                         lab={"text": "Line one hundred.", "direction": "Whispering.", "pace": "slow",
                              "engine": DIRECTABLE, "version_id": 1})
    use(client, tried)
    with db.session(game) as s:
        ann = current(s, line_id)
        assert (ann.direction, ann.pace, ann.source) == ("Whispering.", "slow", annotate.HUMAN)
        line = s.get(Line, line_id)
        assert line.spoken_override == "Line one hundred." and line.status == "voiced"


def test_an_older_take_brings_back_the_direction_it_was_made_with(client, game):
    line_id = setup_line(client, game)
    with db.session(game) as s:
        first = direct(s, line_id, "Calmly.")
        s.commit()
        old = add_take(s, line_id, "Calmly.", status="selected")
        direct(s, line_id, "Angrily.", source=annotate.HUMAN)
        s.commit()
        state.recompute_lines(s, [line_id])
        add_take(s, line_id, "Angrily.")
        assert s.get(Line, line_id).status == "stale"
    detail = client.get(f"{client.base}/lines/{line_id}").json()
    assert {t["id"]: t["differs"]["direction"] for t in detail["takes"]}[old] is True

    use(client, old)
    with db.session(game) as s:
        ann = current(s, line_id)
        assert ann.id == first.id and ann.source != annotate.HUMAN     # the same row, who wrote it kept
        assert s.get(Line, line_id).status == "voiced"
        assert len(s.exec(select(Annotation).where(Annotation.line_id == line_id)).all()) == 2   # nothing copied


def test_an_undirected_take_on_a_line_directed_since_means_no_direction(client, game):
    line_id = setup_line(client, game)
    with db.session(game) as s:
        plain = add_take(s, line_id, None)
        direct(s, line_id, "Calmly.")
        s.commit()
    use(client, plain)
    with db.session(game) as s:
        ann = current(s, line_id)
        assert (ann.direction or "", ann.source) == ("", annotate.HUMAN)    # the director leaves it alone
        assert s.get(Line, line_id).status == "voiced"


def test_an_older_take_never_brings_old_words(client, game):
    """Its clip says words the line no longer has, so it is out of date."""
    line_id = setup_line(client, game)
    with db.session(game) as s:
        old = add_take(s, line_id, None, text="Line one-oh-oh.")
    use(client, old)
    with db.session(game) as s:
        line = s.get(Line, line_id)
        assert line.spoken_override is None and line.status == "stale"


def test_approving_an_older_take_uses_it_the_same_way(client, game):
    line_id = setup_line(client, game)
    with db.session(game) as s:
        first = direct(s, line_id, "Calmly.")
        s.commit()
        old = add_take(s, line_id, "Calmly.")
        direct(s, line_id, "Angrily.")
        s.commit()
    assert client.post(f"{client.base}/takes/{old}/approve").status_code == 200
    with db.session(game) as s:
        assert current(s, line_id).id == first.id and s.get(Line, line_id).status == "approved"


def test_lab_settings_are_checked(client, game, monkeypatch):
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda project_id, job_type, params, title:
                        queued.append(params) or jobs.Job(id=0, type=job_type, title=title))
    line_id = setup_line(client, game)
    ask = {"line_id": line_id, "text": "Line 100.", "direction": "Softly.", "engine": DIRECTABLE, "version_id": 1}
    assert client.post(f"{client.base}/lab", json={**ask, "pace": "medium"}).status_code == 400
    assert client.post(f"{client.base}/lab", json={**ask, "pace": "slow"}).status_code == 200
    assert (queued[0]["direction"], queued[0]["pace"]) == ("Softly.", "slow")
