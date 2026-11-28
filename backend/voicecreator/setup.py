"""`voicecreator setup`: get this machine ready.

Creates each engine's Python environment with uv, downloads the models, and
checks Ollama. `voicecreator setup --check` only reports what is and isn't in
place, and changes nothing.

Environments are created under the projects folder (see settings.env_dir)
unless Settings points an engine at an environment that already exists.
"""
import json
import shutil
import subprocess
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


def _hf_cached(repo: str) -> bool:
    from huggingface_hub.constants import HF_HUB_CACHE
    cache = Path(HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))
    return any(cache.glob("snapshots/*/*"))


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
    return {
        "uv": shutil.which("uv") is not None,
        "envs": {env: {"python": settings.env_python(env), "found": Path(settings.env_python(env)).is_file(),
                       "managed": not cfg["envs"].get(env, {}).get("python")} for env in ENVS},
        "models": [{"name": m, "found": _hf_cached(m)} for m in QWEN_MODELS]
                  + [{"name": whisper_repo, "found": _hf_cached(whisper_repo)}],
        "ollama": ollama_state(),
        "gpu": shutil.which("nvidia-smi") is not None,
    }


def report(state: dict) -> list[str]:
    """The check as lines of text, each starting OK or MISSING."""
    mark = lambda ok: "OK     " if ok else "MISSING"  # noqa: E731
    lines = [f"{mark(state['uv'])} uv, which builds the engine environments",
             f"{mark(state['gpu'])} an NVIDIA GPU (nvidia-smi)"]
    for env, e in state["envs"].items():
        lines.append(f"{mark(e['found'])} the {env} environment: {e['python']}")
    for m in state["models"]:
        lines.append(f"{mark(m['found'])} model {m['name']}")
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


def run(skip_models: bool = False, say=print) -> bool:
    """Build what is missing. Returns True when everything is in place afterwards."""
    state = check()
    if not state["uv"]:
        say("uv isn't installed. Get it from https://docs.astral.sh/uv/ and run this again.")
        return False
    for env, e in state["envs"].items():
        if e["found"]:
            say(f"The {env} environment is already there.")
            continue
        if not e["managed"]:
            say(f"Settings points the {env} environment at {e['python']}, which doesn't exist. "
                "Clear that setting to have one created, or fix the path.")
            continue
        say(f"Creating the {env} environment. This downloads several gigabytes the first time.")
        for cmd in env_commands(env):
            say("  " + " ".join(cmd))
            if subprocess.run(cmd).returncode != 0:
                say(f"That step failed, so the {env} environment isn't ready.")
                return False
    if not skip_models:
        from huggingface_hub import snapshot_download
        for m in state["models"]:
            if m["found"]:
                continue
            say(f"Downloading {m['name']}…")
            snapshot_download(m["name"])
    say("")
    final = check()
    for line in report(final):
        say(line)
    return (all(e["found"] for e in final["envs"].values()) and all(m["found"] for m in final["models"])
            and final["ollama"]["has_model"])
