"""A tiny made-up game, ingested into a throwaway project."""
import io

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from voicecreator import db, projects, state
from voicecreator.models import Project, now

ROWS = [
    {"ident": "start_00000001", "who": "", "raw": "Once upon a time.", "file": "game/script.rpy", "line_no": 10},
    {"ident": "start_00000002", "who": "", "raw": "......", "file": "game/script.rpy", "line_no": 11},
    {"ident": "home_00000003", "who": "", "raw": "Where am I?", "file": "game/script.rpy", "line_no": 30},
    {"ident": "home_00000004", "who": "q", "raw": "About {i}time{/i}!", "file": "game/script.rpy", "line_no": 31},
    {"ident": "later_00000005", "who": "q", "raw": "Who are you?", "file": "game/other.rpy", "line_no": 5},
]


def wav_bytes(seconds: float = 2.0, sr: int = 24000) -> bytes:
    t = np.arange(int(seconds * sr)) / sr
    buf = io.BytesIO()
    sf.write(buf, (0.1 * np.sin(2 * np.pi * 220 * t)).astype("float32"), sr, format="WAV")
    return buf.getvalue()


@pytest.fixture
def game(tmp_path, monkeypatch):
    """An extracted project with no voices. Yields its ID."""
    monkeypatch.setenv("RVC_PROJECTS_DIR", str(tmp_path / "projects"))
    (tmp_path / "game" / "game").mkdir(parents=True)
    db.engine_for("t", create=True)
    with db.session("t") as s:
        s.add(Project(id=1, name="t", game_path=str(tmp_path / "game"), extracted_at=now(),
                      state_version=state.STATE_VERSION))
        projects.ingest(s, [dict(r) for r in ROWS], {"q": {"display_name": "???", "color": "#888888"}})
        s.commit()
        state.recompute(s)
    yield "t"
    db.forget("t")


@pytest.fixture
def client(game):
    from voicecreator.app import app
    with TestClient(app) as c:
        c.base = f"/api/projects/{game}"
        yield c
