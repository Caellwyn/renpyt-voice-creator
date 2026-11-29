"""End to end on a real copy of Ren'Py: extract, install, voice pack, game update.

Skipped unless RVC_TEST_RENPY names a folder holding Ren'Py's `renpy/` and
`lib/` folders and a launcher `.py` file: the Ren'Py SDK, or any game built
with it. The test copies the engine into a temporary folder, writes a six-line
game of its own, and asks the game's own Ren'Py what auto-voice would play.
"""
import json
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from conftest import wav_bytes
from voicecreator import audio, db, state
from voicecreator.models import Line, Project, Take, Voice, VoiceRule, VoiceVersion
from voicecreator.renpy import detect, extract, hook

ENGINE = os.environ.get("RVC_TEST_RENPY")
pytestmark = pytest.mark.skipif(not ENGINE, reason="set RVC_TEST_RENPY to a Ren'Py SDK or game folder")

CHECK = Path(__file__).with_name("renpy_check.py")
SCRIPT = '''define m = Character("Mira")
define t = Character("Tomas")

label start:
    "The station was quiet at night."
    m "You're late again."
    t "The tram broke down. Honestly."
    m "Sure it did."
    "She handed him a cup of tea anyway."
    t "Thanks. I mean it."
    return
'''


def make_game(dest: Path) -> Path:
    src = Path(ENGINE)
    launcher = Path(detect.detect(str(src))["launcher"])
    shutil.copytree(src / "renpy", dest / "renpy")
    shutil.copytree(src / "lib", dest / "lib")
    shutil.copyfile(src / launcher, dest / "Tiny.py")
    (dest / "game").mkdir()
    (dest / "game" / "script.rpy").write_text(SCRIPT, encoding="utf-8")
    return dest


def in_game(game: Path, tmp_path: Path) -> dict:
    """What the game's own Ren'Py would play for each line."""
    info = detect.detect(str(game))
    out = tmp_path / "check.json"
    out.unlink(missing_ok=True)
    proc = subprocess.run([str(game / info["python"]), str(CHECK), str(game / "Tiny.py"), str(out)],
                          cwd=str(game), capture_output=True, text=True, timeout=300)
    assert out.exists(), proc.stdout[-3000:] + proc.stderr[-3000:]
    return json.loads(out.read_text(encoding="utf-8"))


def finish(c, pid, job):
    for _ in range(1200):
        j = c.get(f"/api/projects/{pid}/jobs/{job['id']}").json()
        if j["status"] in ("done", "failed", "cancelled"):
            assert j["status"] == "done", j
            return j
        time.sleep(0.25)
    raise AssertionError("job never finished")


def test_install_pack_and_update_on_real_renpy(tmp_path, monkeypatch):
    monkeypatch.setenv("RVC_PROJECTS_DIR", str(tmp_path / "projects"))
    game, fresh = make_game(tmp_path / "game_a"), make_game(tmp_path / "game_b")
    from voicecreator.app import app
    c = TestClient(app)

    pid = c.post("/api/projects", json={"game_path": str(game), "name": "Tiny"}).json()["id"]
    jobs = c.get(f"/api/projects/{pid}/jobs").json()
    finish(c, pid, (jobs.get("jobs") if isinstance(jobs, dict) else jobs)[0])

    # A cast, and a clip for every line, saved the way generation saves them.
    folder = db.project_dir(pid)
    raw = tmp_path / "raw.wav"
    raw.write_bytes(wav_bytes(1.0))
    with db.session(pid) as s:
        lines = s.exec(select(Line).where(Line.active == True).order_by(Line.order)).all()  # noqa: E712
        assert [line.who for line in lines] == ["", "m", "t", "m", "", "t"]
        engine, version_of = s.get(Project, 1).default_engine, {}
        for who in ("", "m", "t"):
            voice = Voice(name=who or "narrator")
            s.add(voice)
            s.flush()
            version = VoiceVersion(voice_id=voice.id, number=1, ref_clip="r.wav", ref_text="Hi.", is_current=True)
            s.add(version)
            s.add(VoiceRule(who=who, voice_id=voice.id, scope="global"))
            s.flush()
            version_of[who] = version.id
        s.commit()
        state.recompute(s)
        for line in lines:
            rel = f"takes/{line.ident}/t1.ogg"
            info = audio.finish(raw, folder / rel, -18.0)
            s.add(Take(line_id=line.id, file=rel, engine=engine, text_sent=state.effective_spoken(line),
                       voice_version_id=version_of[line.who], duration=info["duration"], status="selected"))
        s.commit()
        state.recompute_lines(s, [line.id for line in lines])
        ident = {line.text: line.ident for line in lines}
        assert {s.get(Line, line.id).status for line in lines} == {"voiced"}

    # Installed: the game's own Ren'Py finds a clip for every line, under the extracted IDs.
    finish(c, pid, c.post(f"/api/projects/{pid}/install").json())
    found = in_game(game, tmp_path)
    assert found["has_voice"] is True
    assert {x["id"] for x in found["lines"]} == set(ident.values())
    assert all(x["loadable"] for x in found["lines"])

    # A voice pack unzipped into the main folder of a fresh copy plays the same.
    finish(c, pid, c.post(f"/api/projects/{pid}/export").json())
    pack = next((folder / "exports").glob("*.zip"))
    assert not any(x["loadable"] for x in in_game(fresh, tmp_path)["lines"])
    with zipfile.ZipFile(pack) as z:
        z.extractall(fresh)
    assert all(x["loadable"] for x in in_game(fresh, tmp_path)["lines"])

    # The game is updated: a line reworded, one removed, one added.
    script = game / "game" / "script.rpy"
    script.write_text(script.read_text(encoding="utf-8")
                      .replace('m "Sure it did."', 'm "Sure it did, Tomas."')
                      .replace('    t "Thanks. I mean it."\n', '')
                      .replace('    return', '    m "Drink it before it goes cold."\n    return'), encoding="utf-8")
    finish(c, pid, c.post(f"/api/projects/{pid}/extract").json())
    orphans = {o["text"]: o for o in c.get(f"/api/projects/{pid}/update/orphans").json()["orphans"]}
    assert set(orphans) == {"Sure it did.", "Thanks. I mean it."}
    reworded, removed = orphans["Sure it did."], orphans["Thanks. I mean it."]
    assert reworded["match"]["text"] == "Sure it did, Tomas." and removed["match"] is None
    assert c.post(f"/api/projects/{pid}/update/carry", json={
        "from_line_id": reworded["line_id"], "to_line_id": reworded["match"]["line_id"]}).status_code == 200
    assert c.post(f"/api/projects/{pid}/update/archive", json={"line_ids": [removed["line_id"]]}).status_code == 200

    with db.session(pid) as s:
        status = {line.text: line.status for line in s.exec(select(Line).where(Line.active == True)).all()}  # noqa: E712
    assert status.pop("Sure it did, Tomas.") == "stale"            # carried over, words changed
    assert status.pop("Drink it before it goes cold.") == "unvoiced"
    assert set(status.values()) == {"voiced"}                       # the rest untouched
    assert list((folder / "archive").rglob("*.ogg"))

    # Reinstalled: five lines play, the new one is silent, the removed line's clip is gone.
    finish(c, pid, c.post(f"/api/projects/{pid}/install").json())
    found = in_game(game, tmp_path)
    assert len(found["lines"]) == 6 and sum(x["loadable"] for x in found["lines"]) == 5
    assert not (game / "game" / "voice" / f"{ident['Thanks. I mean it.']}.ogg").exists()

    c.post(f"/api/projects/{pid}/uninstall")
    assert not (game / "game" / hook.HOOK_NAME).exists()
    assert not list((game / "game" / "voice").glob("*.ogg"))
    db.forget(pid)


FLOW = """define m = Character("Mira")

label extras:
    "A bonus scene: first in the file, never reached in play."
    return

label start:
    call prologue
    jump chapter_one

label prologue:
    "Long ago."
    return

label chapter_one:
    m "Here we go."
    menu:
        "Left":
            jump left_path
        "Right":
            jump right_path

label right_path:
    m "Right it is."
    return

label left_path:
    m "Left it is."
    return
"""


def test_the_story_walk_follows_play_order(tmp_path):
    """Calls first, then on; every menu choice in turn; never what play can't reach."""
    game = make_game(tmp_path / "flow_game")
    (game / "game" / "script.rpy").write_text(FLOW, encoding="utf-8")
    info = detect.detect(str(game))
    order, note = extract.run_story_walk(game, info["python"], info["launcher"], tmp_path / "order.txt")
    assert order == ["start", "prologue", "chapter_one", "left_path", "right_path"], note
