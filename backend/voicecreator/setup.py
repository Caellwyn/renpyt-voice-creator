"""`voicecreator setup`: get this machine ready.

Creates each engine's Python environment with uv, downloads the models, and
checks Ollama. `voicecreator setup --check` only reports what is and isn't in
place, and changes nothing.

Environments are created under the projects folder (see settings.env_dir)
unless Settings points an engine at an environment that already exists.
"""
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import settings
from .engines.registry import ENGINES

PYTHON_VERSION = "3.12"
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"

# What each environment needs, as arguments to `uv pip install`. The Qwen
# pins come from the experiment: flash-attn is not needed.
ENVS = {
    "qwen": [
        ["torch==2.8.0+cu128", "torchaudio==2.8.0+cu128", "--index-url", TORCH_INDEX],
        ["qwen-tts", "soundfile"],
    ],
    "whisper": [
        ["faster-whisper", "soundfile"],
    ],
}

QWEN_MODELS = sorted({m for e in ENGINES.values() for m in (e["model"], e.get("design_model")) if m})
# Whisper only checks clips, and only when asked, so it is set up only when
# asked for (`setup --whisper`, or the button in Settings). Missing, it doesn't
# stop the app being ready.
OPTIONAL_ENVS = {"whisper"}

# What the machine needs. An 8 GB card reports 8,188 MiB, and a 16 GB machine a
# little under 16 GB, hence the odd numbers. Below MIN_VRAM_GB the models spill
# into system memory, which works on Windows but slowly, and needs SLOW_RAM_GB.
MIN_VRAM_GB = 7.5
MIN_RAM_GB = 8
SLOW_RAM_GB = 15
# Space each part takes, rounded up from one machine: the Qwen environment is
# about 8 GB installed, the three Qwen models about 13 GB, Ollama's model 6 GB.
SPACE_GB = {"envs": 9, "models": 14, "ollama": 7}
MARKER = ".rvc-complete"        # written into an environment once every package is in


def _hf_dir(repo: str) -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE
    return Path(HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))


def _hf_cached(repo: str) -> bool:
    """Whether a model has finished downloading: its weights are there (for
    Qwen3-TTS, the speech tokenizer's too) and nothing is half downloaded."""
    cache = _hf_dir(repo)
    if any(cache.glob("blobs/*.incomplete")):
        return False
    for snapshot in cache.glob("snapshots/*"):
        weights = [p for p in snapshot.rglob("*") if p.suffix in (".safetensors", ".bin") and p.is_file()]
        if weights and ("Qwen3-TTS" not in repo or any(p.parent.name == "speech_tokenizer" for p in weights)):
            return True
    return False


def gpu_info() -> dict | None:
    """The NVIDIA card's name, video memory and driver, or None without one."""
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        line = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                               "--format=csv,noheader,nounits"], capture_output=True, text=True,
                              timeout=10, creationflags=flags).stdout.strip().splitlines()[0]
        name, total, driver = [p.strip() for p in line.split(",")]
    except Exception:
        return None
    try:
        vram = round(float(total) / 1024, 1)
    except ValueError:              # "[N/A]": a card that won't say
        vram = None
    return {"name": name, "vram_gb": vram, "driver": driver}


def memory_gb() -> float | None:
    """The machine's memory, or None when it can't be read."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong),
                            ("total_page", ctypes.c_ulonglong), ("free_page", ctypes.c_ulonglong),
                            ("total_virtual", ctypes.c_ulonglong), ("free_virtual", ctypes.c_ulonglong),
                            ("free_extended", ctypes.c_ulonglong)]
            st = Status(length=ctypes.sizeof(Status))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return None
            return round(st.total / 2**30, 1)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except Exception:
        return None


def _free_gb(path: Path) -> float | None:
    """Free space on the drive a path is (or will be) on."""
    for folder in (path, *path.parents):
        if folder.exists():
            return round(shutil.disk_usage(folder).free / 2**30, 1)
    return None


def ollama_models_dir() -> Path:
    return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


def ollama_state() -> dict:
    cfg = settings.load()["ollama"]
    try:
        with urllib.request.urlopen(cfg["url"].rstrip("/") + "/api/tags", timeout=4) as resp:
            names = [m["name"] for m in json.loads(resp.read()).get("models", [])]
    except Exception:
        return {"running": False, "model": cfg["model"], "has_model": False, "url": cfg["url"]}
    wanted = cfg["model"]
    has = wanted in names or (":" not in wanted and f"{wanted}:latest" in names)
    return {"running": True, "model": wanted, "has_model": has, "url": cfg["url"]}


def check() -> dict:
    """What is in place. Used by the command line and by the Settings screen."""
    cfg = settings.load()
    whisper_model = cfg["qa"]["whisper_model"]
    whisper_repo = whisper_model if "/" in whisper_model else f"Systran/faster-whisper-{whisper_model}"
    envs = {}
    for env in ENVS:
        python = Path(settings.env_python(env))
        managed = not cfg["envs"].get(env, {}).get("python")
        # One the app builds counts only once setup finished it; a half-built one
        # (a failed or stopped install) is finished by running setup again.
        done = python.is_file() and (not managed or (settings.env_dir(env) / MARKER).is_file())
        envs[env] = {"python": str(python), "found": done, "managed": managed,
                     "partial": python.is_file() and not done, "optional": env in OPTIONAL_ENVS}
    models = ([{"name": m, "found": _hf_cached(m), "optional": False} for m in QWEN_MODELS]
              + [{"name": whisper_repo, "found": _hf_cached(whisper_repo), "optional": True}])
    ollama = ollama_state()
    gpu = gpu_info()
    space = []
    for part, missing, folder, what in (
            ("envs", any(e["managed"] and not e["found"] and not e["optional"] for e in envs.values()),
             settings.env_dir("qwen"), "The speech engines"),
            ("models", any(not m["found"] and not m["optional"] for m in models), _hf_dir(QWEN_MODELS[0]).parent,
             "The speech models"),
            ("ollama", ollama["running"] and not ollama["has_model"], ollama_models_dir(), "The director model")):
        if missing:
            space.append({"what": what, "needs_gb": SPACE_GB[part], "free_gb": _free_gb(folder),
                          "drive": Path(folder).anchor or str(folder)})
    state = {
        "uv": shutil.which("uv") is not None,
        "envs": envs, "models": models, "ollama": ollama,
        "gpu": gpu is not None, "gpu_info": gpu, "memory_gb": memory_gb(), "space": space,
    }
    state["verdict"] = verdict(state)
    return state


def verdict(state: dict) -> dict:
    """Whether this machine can run the speech models: "ready", "slow" (they
    spill from video memory into system memory, which works, slowly) or
    "cannot"; and why, in plain words."""
    gpu, ram = state["gpu_info"], state["memory_gb"]
    problems = []
    if gpu is None:
        problems.append("No NVIDIA graphics card was found. The speech models run only on NVIDIA cards, "
                        f"ideally with {MIN_VRAM_GB + 0.5:.0f} GB of video memory or more.")
    if ram is not None and ram < MIN_RAM_GB:
        problems.append(f"This computer has {ram:.0f} GB of memory. The app needs at least {MIN_RAM_GB} GB.")
    slow = gpu is not None and gpu["vram_gb"] is not None and gpu["vram_gb"] < MIN_VRAM_GB
    if slow and ram is not None and ram < SLOW_RAM_GB:
        problems.append(f"The graphics card has {gpu['vram_gb']:.0f} GB of video memory, so the models would spill "
                        f"into system memory, which needs 16 GB or more. This computer has {ram:.0f} GB.")
    for need in state["space"]:
        if need["free_gb"] is not None and need["free_gb"] < need["needs_gb"]:
            problems.append(f"{need['what']} need about {need['needs_gb']} GB free on {need['drive']}, "
                            f"which has {need['free_gb']:.0f} GB.")
    level = "cannot" if problems else "slow" if slow else "ready"
    note = None
    if level == "slow":
        note = (f"Your graphics card has {gpu['vram_gb']:.0f} GB of video memory, and these models need about 8. "
                "They will spill into your computer's main memory instead. That works, but voicing takes much "
                "longer, and the computer may be slow to use while it runs.")
    return {"level": level, "problems": problems, "note": note}


def speech_ready(state: dict) -> bool:
    """Whether everything voicing needs is in place; Whisper is optional."""
    return (all(e["found"] for e in state["envs"].values() if not e.get("optional"))
            and all(m["found"] for m in state["models"] if not m.get("optional")))


def report(state: dict) -> list[str]:
    """The check as lines of text, each starting OK, MISSING, or OPTIONAL for
    a part only set up when asked for."""
    def mark(found, optional=False):
        return "OK     " if found else "OPTIONAL" if optional else "MISSING"
    gpu = state.get("gpu_info")
    card = f": {gpu['name']}, {gpu['vram_gb']} GB" if gpu and gpu.get("vram_gb") else ""
    lines = [f"{mark(state['uv'])} uv, which builds the engine environments",
             f"{mark(state['gpu'])} an NVIDIA GPU (nvidia-smi){card}"]
    for env, e in state["envs"].items():
        lines.append(f"{mark(e['found'], e.get('optional'))} the {env} environment: {e['python']}"
                     + ("  (only for checking clips; add it with: voicecreator setup --whisper)"
                        if e.get("optional") and not e["found"] else ""))
    for m in state["models"]:
        lines.append(f"{mark(m['found'], m.get('optional'))} model {m['name']}")
    o = state["ollama"]
    lines.append(f"{mark(o['running'])} Ollama at {o['url']}")
    lines.append(f"{mark(o['has_model'])} Ollama model {o['model']}"
                 + ("" if o["has_model"] else f"  (get it with: ollama pull {o['model']})"))
    return lines


def env_commands(env: str) -> list[list[str]]:
    """The uv commands that build one environment."""
    folder, python = str(settings.env_dir(env)), settings.env_python(env)
    return [["uv", "venv", "--python", PYTHON_VERSION, folder]] + [
        ["uv", "pip", "install", "--python", python, *packages] for packages in ENVS[env]]


def run(skip_models: bool = False, say=print, whisper: bool = False) -> bool:
    """Build what is missing, and Whisper only when asked for. Returns True when
    everything wanted is in place afterwards."""
    state = check()
    if not state["uv"]:
        say("uv isn't installed. Get it from https://docs.astral.sh/uv/ and run this again.")
        return False
    for env, e in state["envs"].items():
        if e["optional"] and not whisper:
            continue
        if e["found"]:
            say(f"The {env} environment is already there.")
            continue
        if not e["managed"]:
            say(f"Settings points the {env} environment at {e['python']}, which doesn't exist. "
                "Clear that setting to have one created, or fix the path.")
            continue
        commands = env_commands(env)
        if e["partial"]:
            say(f"Finishing the {env} environment, which a previous setup didn't complete.")
            commands = commands[1:]             # it exists; the installs pick up where they stopped
        else:
            say(f"Creating the {env} environment. This downloads several gigabytes the first time.")
        for cmd in commands:
            say("  " + " ".join(cmd))
            if subprocess.run(cmd).returncode != 0:
                say(f"That step failed, so the {env} environment isn't ready. Run setup again to retry it.")
                return False
        (settings.env_dir(env) / MARKER).write_text("complete\n", encoding="utf-8")
    if not skip_models:
        from huggingface_hub import snapshot_download
        for m in state["models"]:
            if m["found"] or (m["optional"] and not whisper):
                continue
            say(f"Downloading {m['name']}…")
            snapshot_download(m["name"])
    say("")
    final = check()
    for line in report(final):
        say(line)
    wanted = speech_ready(final) and (not whisper or (final["envs"]["whisper"]["found"]
                                                      and all(m["found"] for m in final["models"] if m["optional"])))
    return wanted and final["ollama"]["has_model"]
