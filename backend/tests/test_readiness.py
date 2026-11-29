"""Whether a machine can run the speech models, and what it remembers."""
import pytest

from voicecreator import guide, setup


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """A machine to describe: setup.check() with readings put in by the test."""
    monkeypatch.setenv("RVC_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(setup, "ollama_state",
                        lambda: {"running": True, "model": "m", "has_model": True, "url": "u"})
    monkeypatch.setattr(setup, "_hf_cached", lambda repo: True)
    reading = {"gpu": {"name": "Card", "vram_gb": 8.0, "driver": "1"}, "ram": 32.0, "free": 500.0}
    monkeypatch.setattr(setup, "gpu_info", lambda: reading["gpu"])
    monkeypatch.setattr(setup, "memory_gb", lambda: reading["ram"])
    monkeypatch.setattr(setup, "_free_gb", lambda path: reading["free"])
    return reading


def level(): return setup.check()["verdict"]["level"]


def test_an_8_gb_card_is_ready(machine):
    machine["gpu"]["vram_gb"] = 8.0             # what an 8 GB card reports, near enough
    assert level() == "ready"


def test_a_smaller_card_runs_slowly_with_enough_memory(machine):
    machine["gpu"]["vram_gb"] = 6.0
    v = setup.check()["verdict"]
    assert v["level"] == "slow" and "6 GB" in v["note"]
    machine["ram"] = 12.0                       # spilling into 12 GB won't do
    assert level() == "cannot"


def test_no_nvidia_card_or_too_little_memory_cannot_run(machine):
    machine["gpu"] = None
    assert level() == "cannot" and "NVIDIA" in setup.check()["verdict"]["problems"][0]
    machine["gpu"] = {"name": "Card", "vram_gb": None, "driver": "1"}     # a card that won't say how much
    assert level() == "ready"
    machine["ram"] = 6.0
    assert level() == "cannot"


def test_too_little_disk_space_for_what_is_missing(machine, monkeypatch):
    monkeypatch.setattr(setup, "_hf_cached", lambda repo: False)
    machine["free"] = 5.0
    v = setup.check()["verdict"]
    assert v["level"] == "cannot" and any("speech models" in p for p in v["problems"])


def test_an_environment_counts_once_setup_finished_it(machine, tmp_path):
    from voicecreator import settings
    python = __import__("pathlib").Path(settings.env_python("qwen"))
    python.parent.mkdir(parents=True)
    python.write_text("")
    qwen = setup.check()["envs"]["qwen"]
    assert (qwen["found"], qwen["partial"]) == (False, True)          # an install that stopped half way
    (settings.env_dir("qwen") / setup.MARKER).write_text("complete")
    assert setup.check()["envs"]["qwen"]["found"]


def test_the_machine_remembers_its_answers(machine):
    assert guide.load() == guide.DEFAULTS
    guide.change(accepted_slow=True, learned=["cast"])
    guide.change(learned=["voices"])
    assert guide.load() == {"off": False, "learned": ["cast", "voices"], "accepted_slow": True}
    assert guide.change(forget=True)["learned"] == []


def test_engine_failures_are_explained():
    from voicecreator.engines.base import explain
    assert explain("torch.OutOfMemoryError: CUDA out of memory.").startswith("The graphics card ran out of memory")
    assert explain("RuntimeError: Found no NVIDIA driver on your system.").startswith("No NVIDIA graphics card")
    assert explain("ValueError: odd") == "ValueError: odd"


def test_the_setup_log_reads_as_it_would_on_screen():
    """Windows ends lines with \r\n, which once left every line empty."""
    from voicecreator.setup_task import last_lines
    log = "The qwen environment is already there.\r\nDownloading x\r 10%\r 55%\r100%\r\nOK      done\r\n"
    assert last_lines(log) == ["The qwen environment is already there.", "100%", "OK      done"]


def test_whisper_is_optional(machine, monkeypatch):
    """Missing Whisper doesn't stop the app being ready, or count against disk space."""
    from pathlib import Path
    from voicecreator import settings
    monkeypatch.setattr(setup, "_hf_cached", lambda repo: "whisper" not in repo)
    python = Path(settings.env_python("qwen"))
    python.parent.mkdir(parents=True)
    python.write_text("")
    (settings.env_dir("qwen") / setup.MARKER).write_text("complete")
    state = setup.check()
    assert setup.speech_ready(state) and not state["envs"]["whisper"]["found"]
    assert state["space"] == []
    assert any(line.startswith("OPTIONAL") and "whisper" in line for line in setup.report(state))
