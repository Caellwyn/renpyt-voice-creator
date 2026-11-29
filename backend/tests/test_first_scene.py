"""Suggesting where to start, and remembering the choice."""
from voicecreator import db, projects, state
from voicecreator.models import Project, now


def make(tmp_path, monkeypatch, scenes, order=None):
    """A project of made-up scenes: label -> (file, [speaker per line])."""
    monkeypatch.setenv("RVC_PROJECTS_DIR", str(tmp_path / "projects"))
    rows, n = [], 0
    for label, (file, speakers) in scenes.items():
        for who in speakers:
            n += 1
            rows.append({"ident": f"{label}_{n:08x}", "who": who, "raw": f"Line {n}.", "file": file, "line_no": n})
    db.engine_for("s", create=True)
    with db.session("s") as s:
        s.add(Project(id=1, name="s", game_path=str(tmp_path), extracted_at=now(), state_version=state.STATE_VERSION))
        projects.ingest(s, rows, {"a": {"display_name": "Ava"}})
        s.commit()
        projects.set_story_order(s, order or [])
    from fastapi.testclient import TestClient
    from voicecreator.app import app
    return TestClient(app)


def labels(items):
    return [sc["label"] for sc in items]


def test_where_the_game_begins_follows_play_not_file_names(tmp_path, monkeypatch):
    c = make(tmp_path, monkeypatch, {
        "bonus": ("game/aaa_extras.rpy", ["a", "b"] * 10),        # first by file name
        "start": ("game/script.rpy", ["", ""]),                   # only calls the opening
        "opening": ("game/ch1.rpy", ["", "a", "b"] * 10),
        "later": ("game/ch1.rpy", ["a", "b"] * 15),
    }, order=["start", "opening", "later"])
    got = c.get("/api/projects/s/scene-suggestions").json()
    assert got["story_known"] and got["beginning"]["label"] == "opening"
    assert got["beginning"]["speakers"] == ["Narration", "Ava", "b"] and got["beginning"]["first_line"]
    assert labels(got["easy"]) == ["later", "bonus"]                # earliest in play first; never-reached last
    db.forget("s")


def test_without_the_order_of_play_start_and_the_smallest_cast(tmp_path, monkeypatch):
    c = make(tmp_path, monkeypatch, {
        "start": ("game/script.rpy", ["", "a"] * 10),
        "crowd": ("game/script.rpy", ["a", "b", "c", "d"] * 8),
        "duo": ("game/script.rpy", ["a", "b"] * 15),
        "tiny": ("game/script.rpy", ["a"] * 3),
    })
    got = c.get("/api/projects/s/scene-suggestions").json()
    assert not got["story_known"] and got["beginning"]["label"] == "start"
    assert labels(got["easy"]) == ["duo"]                           # "crowd" has four speakers, "tiny" three lines
    db.forget("s")


def test_the_choice_is_remembered(tmp_path, monkeypatch):
    c = make(tmp_path, monkeypatch, {"start": ("game/script.rpy", ["a"] * 6)})
    assert c.get("/api/projects/s").json()["first_scene"] is None
    assert c.patch("/api/projects/s", json={"first_scene": "nowhere"}).status_code == 400
    assert c.patch("/api/projects/s", json={"first_scene": "start"}).json()["first_scene"] == "start"
    assert c.patch("/api/projects/s", json={"first_scene": ""}).json()["first_scene"] == ""
    db.forget("s")


def test_the_guide_sees_where_a_first_scene_stands(tmp_path, monkeypatch):
    c = make(tmp_path, monkeypatch, {"start": ("game/script.rpy", ["", "a", "a"])})
    b = "/api/projects/s"
    assert c.get(f"{b}/guide").json()["scene"] is None
    c.patch(b, json={"first_scene": "start"})
    got = c.get(f"{b}/guide").json()
    assert (got["needs_voice"], got["needs_clip"], got["lines"], got["voiced"]) == (["Narration", "Ava"], [], 3, 0)
    voice = c.post(f"{b}/roster", json={"who": "a", "name": "ava"}).json()
    got = c.get(f"{b}/guide").json()
    assert (got["needs_voice"], got["needs_clip"]) == (["Narration"], ["ava"])
    assert (got["hand_directions"], got["model_directions"], got["retaken"], got["installed"]) == (0, 0, False, False)
    db.forget("s")
