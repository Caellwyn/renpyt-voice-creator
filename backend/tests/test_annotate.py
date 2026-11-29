"""The director job, with the model replaced by a scripted stand-in."""
from sqlmodel import select

from voicecreator import annotate, db, gpu, jobs
from voicecreator.models import Annotation, Line, Scene


def run(game, monkeypatch, answers, redo=False, label="home"):
    """Run the annotate job in-process. `answers` maps a line's text to the model's reply for it."""
    prompts = []

    def fake_chat(cfg, system, user, schema):
        prompts.append(user)
        if schema is annotate.NOTES_SCHEMA:
            return {"notes": "She teases; he is lost."}
        listed = user.split("LINES TO DIRECT:\n")[1].splitlines()
        out = []
        for row in listed:
            n, text = int(row[1:row.index("]")]), row.split(": ", 1)[1]
            out.append({"n": n, "pace": "normal", "emotion": "wry", **answers.get(text, {"text": text, "direction": "Plainly."})})
        return {"lines": out}

    monkeypatch.setattr(annotate, "chat", fake_chat)
    monkeypatch.setattr(gpu, "release_workers", lambda: None)
    monkeypatch.setattr(gpu, "stop_ollama", lambda: None)
    with db.session(game) as s:
        plan = annotate.plan(s, [label], redo)

    class Ctx(jobs.Reporter):
        def update(self, *a, **k): pass
        def checkpoint(self): pass

    annotate.annotate(Ctx(game, 0, {"plan": plan, "redo": redo}))
    return prompts


def current(game):
    with db.session(game) as s:
        rows = s.exec(select(Line.text, Annotation.direction, Annotation.source).join(
            Annotation, Annotation.line_id == Line.id).where(Annotation.is_current == True)).all()  # noqa: E712
        return {text: (direction, source) for text, direction, source in rows}


def test_scene_is_read_whole_then_directed(game, monkeypatch):
    prompts = run(game, monkeypatch, {})
    # The read-through and every direction request carry the full scene.
    assert len(prompts) == 2 and all("Where am I?" in p and "About time!" in p for p in prompts)
    assert "PREVIOUSLY" in prompts[0] and "Once upon a time." in prompts[0]
    assert "EMPHASISED WORDS" in prompts[1] and "time" in prompts[1]
    with db.session(game) as s:
        assert s.get(Scene, "home").notes == "She teases; he is lost."
    assert set(current(game)) == {"Where am I?", "About time!"}


def test_answers_for_the_wrong_words_are_rejected(game, monkeypatch):
    run(game, monkeypatch, {"About time!": {"text": "About time, you!", "direction": "Shout."}})
    assert set(current(game)) == {"Where am I?"}


def test_hand_edits_survive_a_redo(game, monkeypatch):
    run(game, monkeypatch, {})
    with db.session(game) as s:
        line = s.exec(select(Line).where(Line.text == "About time!")).one()
        annotate.set_annotation(s, line, "teasing", "fast", "Sing-song.", annotate.HUMAN)
        scene = s.get(Scene, "home")
        scene.notes, scene.notes_source = "My own notes.", annotate.HUMAN
        s.add(scene)
        s.commit()
    prompts = run(game, monkeypatch, {"Where am I?": {"text": "Where am I?", "direction": "Lost."}}, redo=True)
    got = current(game)
    assert got["About time!"] == ("Sing-song.", annotate.HUMAN)
    assert got["Where am I?"][0] == "Lost."
    # Hand-written notes are not rewritten, and they are what the model is given.
    assert len(prompts) == 1 and "My own notes." in prompts[0]


def run_chosen(game, monkeypatch, texts):
    """Direct only the lines with these words, as "Direct these" does."""
    prompts = []

    def fake_chat(cfg, system, user, schema):
        prompts.append(user)
        if schema is annotate.NOTES_SCHEMA:
            return {"notes": "Freshly read."}
        listed = user.split("LINES TO DIRECT:\n")[1].splitlines()
        return {"lines": [{"n": int(r[1:r.index("]")]), "text": r.split(": ", 1)[1], "pace": "normal",
                           "emotion": "wry", "direction": "Newly."} for r in listed]}

    monkeypatch.setattr(annotate, "chat", fake_chat)
    monkeypatch.setattr(gpu, "release_workers", lambda: None)
    monkeypatch.setattr(gpu, "stop_ollama", lambda: None)
    with db.session(game) as s:
        chosen = {}
        for line in s.exec(select(Line).where(Line.text.in_(texts)).order_by(Line.order)).all():
            chosen.setdefault(line.label, []).append(line.id)
        plan = annotate.plan(s, list(chosen), False, chosen)

    class Ctx(jobs.Reporter):
        def update(self, *a, **k): pass
        def checkpoint(self): pass

    annotate.annotate(Ctx(game, 0, {"plan": plan, "redo": False}))
    return prompts, plan


def test_chosen_lines_are_directed_each_with_its_whole_scene(game, monkeypatch):
    """"Direct these": the director still reads every scene whole, but only the
    chosen lines get new directions, a person's are left alone, and the scene's
    notes stay as they are."""
    run(game, monkeypatch, {})                            # home is directed by the model and has notes
    with db.session(game) as s:
        about = s.exec(select(Line).where(Line.text == "About time!")).one()
        annotate.set_annotation(s, about, None, "normal", "Teasing.", annotate.HUMAN)
        s.commit()
    prompts, plan = run_chosen(game, monkeypatch, ["Where am I?", "About time!", "Who are you?"])

    assert [(sc["label"], sc["to_direct"], sc["kept"]) for sc in plan] == [("home", 1, 1), ("later", 1, 0)]
    directed = current(game)
    assert directed["Where am I?"][0] == "Newly."               # the model's own, redone because it was chosen
    assert directed["About time!"] == ("Teasing.", annotate.HUMAN)
    assert directed["Who are you?"][0] == "Newly."
    with db.session(game) as s:
        assert s.get(Scene, "home").notes == "She teases; he is lost."      # not read again
    # One read-through, for the scene that had no notes, and one request per scene.
    reads = [p for p in prompts if "LINES TO DIRECT" not in p]
    asks = [p for p in prompts if "LINES TO DIRECT" in p]
    assert len(reads) == 1 and "Who are you?" in reads[0]
    assert len(asks) == 2 and "About time!" in asks[0] and "About time!" not in asks[0].split("LINES TO DIRECT")[1]


def test_the_route_plans_chosen_lines(client, monkeypatch):
    b = client.base
    ids = [l["id"] for l in client.get(f"{b}/lines").json()["lines"]]
    plan = client.post(f"{b}/annotate", json={"line_ids": ids, "dry_run": True}).json()["plan"]
    assert (plan["scenes"], plan["lines"], plan["kept"]) == (3, 4, 0)       # "......" is skipped
    assert client.post(f"{b}/annotate", json={}).status_code == 400
