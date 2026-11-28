"""Games on older Ren'Py, met with Doki Doki Literature Club (6.99), and getting
out of a project whose extraction failed."""
from pathlib import Path

from sqlmodel import select

from voicecreator import db
from voicecreator.models import Job
from voicecreator.renpy import extract

HEADER = "Identifier\tCharacter\tDialogue\tFilename\tLine Number\n"


def test_old_renpy_falls_back_to_the_apps_own_export(tmp_path, monkeypatch):
    game = tmp_path / "game_root"
    game.mkdir()
    dest = tmp_path / "out" / "dialogue.tab"
    calls = []

    def fake_run(cwd, args):
        calls.append(args[1:])
        if args[-1] == "None":                  # 6.99 has no language argument
            return 2, "DDLC.py: error: unrecognized arguments: None"
        if args[-1] == "dialogue":              # and only reads .rpy files on disk
            (cwd / "dialogue.tab").write_text(HEADER, encoding="utf-8")
            return 0, ""
        Path(args[-1]).write_text(HEADER + "ch0_main_41e273ca\ts\tHi!\tgame/script-ch0.rpy\t12\n", encoding="utf-8")
        Path(args[-1] + ".characters").write_text("s\tSayori\t\n", encoding="utf-8")
        return 0, "rvc_dialogue: wrote 1 lines"

    monkeypatch.setattr(extract, "_run", fake_run)
    out = extract.run_dialogue_export(game, "lib/windows-i686/python.exe", "DDLC.py", dest)
    assert "app's export ran inside the game" in out
    # Started with -EO, as the game's own launcher does, since its library is .pyo only.
    assert all(c[0] == "-EO" for c in calls)
    assert calls[2][1].endswith("rvc_dialogue.py")
    rows, bad = extract.read_dialogue_tab(dest)
    assert [r["ident"] for r in rows] == ["ch0_main_41e273ca"] and bad == 0
    assert extract.read_engine_characters(dest) == {"s": {"display_name": "Sayori", "color": None}}
    assert not (game / "dialogue.tab").exists()      # the empty export it made is cleared away


def test_renpy_8_runs_as_before(tmp_path, monkeypatch):
    game = tmp_path / "game_root"
    game.mkdir()
    calls = []

    def fake_run(cwd, args):
        calls.append(args[1:])
        (cwd / "dialogue.tab").write_text(HEADER + "start_1\t\tHello.\tgame/script.rpy\t3\n", encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(extract, "_run", fake_run)
    extract.run_dialogue_export(game, "lib/py3-windows-x86_64/python.exe", "Game.py", tmp_path / "d.tab")
    assert calls == [[str(game / "Game.py"), ".", "dialogue", "None"]]


def test_a_project_can_be_deleted_unless_a_job_is_running(client, game):
    b = client.base
    folder = db.project_dir(game)
    with db.session(game) as s:
        s.add(Job(type="synth", status="running", title="x"))
        s.commit()
    assert client.delete(b).status_code == 400
    with db.session(game) as s:
        for job in s.exec(select(Job)).all():
            job.status = "done"
            s.add(job)
        s.commit()
    assert client.delete(b).status_code == 200
    assert not folder.exists()
    assert game not in [p["id"] for p in client.get("/api/projects").json()["projects"]]
