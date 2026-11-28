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
