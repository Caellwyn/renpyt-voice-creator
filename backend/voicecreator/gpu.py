"""One model on the GPU at a time.

The job runner is the only caller, and it runs one job at a time, so this
module's job is the hand-over: before TTS work, unload whatever Ollama has in
memory; before Ollama work, unload the TTS model.
"""
import json
import subprocess
import sys
import time
import urllib.request

from . import settings
from .engines.base import WorkerError, WorkerProcess
from .engines.registry import ENGINES

_workers: dict[str, WorkerProcess] = {}     # env name -> running worker


def _ollama(path: str, body: dict | None = None, timeout: float = 30):
    url = settings.load()["ollama"]["url"].rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"{}")


def ollama_loaded() -> list[str]:
    try:
        return [m["name"] for m in _ollama("/api/ps", timeout=3).get("models", [])]
    except Exception:
        return []           # Ollama not running means nothing of its is on the GPU


def ollama_models() -> list[str]:
    """Every model Ollama has pulled, for choosing the director model."""
    return sorted(m["name"] for m in _ollama("/api/tags", timeout=5).get("models", []))


def stop_ollama(wait: float = 20) -> list[str]:
    """Unload Ollama's models and wait until they have really gone: the request
    returns before the memory is free, and a speech model loaded in that gap
    spills into system memory. Returns what was unloaded."""
    names = ollama_loaded()
    for name in names:
        try:
            _ollama("/api/generate", {"model": name, "keep_alive": 0})
        except Exception:
            pass
    deadline = time.time() + wait
    while names and ollama_loaded() and time.time() < deadline:
        time.sleep(0.5)
    return names


def worker(env: str, script: str) -> WorkerProcess:
    """A ready worker, with the GPU cleared of everything else: Ollama's models
    are unloaded, and so is any other worker's model."""
    stop_ollama()
    key = f"{env}/{script}"
    for other, w in list(_workers.items()):
        if other == key and w.alive():
            continue
        if other != key and w.alive():
            try:
                w.call("unload")
                continue
            except WorkerError:
                pass
        w.close()
        del _workers[other]
    if key not in _workers:
        _workers[key] = WorkerProcess(settings.env_python(env), script)
    return _workers[key]


def worker_for(engine: str) -> WorkerProcess:
    """The worker for a TTS engine."""
    spec = ENGINES[engine]
    return worker(spec["env"], spec["worker"])


def has_loaded(model: str) -> bool:
    """Whether this speech model is on the GPU now, so a job needn't wait for it."""
    return any(w.alive() and w.loaded == model for w in _workers.values())


def release_workers():
    """Free the GPU for something else (Ollama). Workers stay alive, unloaded."""
    for env, w in list(_workers.items()):
        try:
            w.call("unload")
        except WorkerError:
            w.close()
            del _workers[env]


def shutdown():
    for w in _workers.values():
        w.close()
    _workers.clear()


def _number(text: str) -> float | None:
    """nvidia-smi prints "[N/A]" for what a card can't report, and this driver
    prints the temperature with decimals."""
    try:
        return float(text)
    except ValueError:
        return None


def status_gpu_only() -> dict | None:
    """What nvidia-smi says about the GPU, or None when it can't be asked."""
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        line = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,power.draw,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=flags).stdout.strip().splitlines()[0]
        name, used, total, util, power, temp = [p.strip() for p in line.split(",")]
        heat = _number(temp)
        return {"name": name, "vram_used_mb": int(used), "vram_total_mb": int(total), "utilization": int(util),
                "power_w": _number(power), "temp_c": round(heat) if heat is not None else None}
    except Exception:
        return None


def status() -> dict:
    out = {"gpu": status_gpu_only(), "tts_model": None, "ollama_models": ollama_loaded()}
    for w in _workers.values():
        if w.alive() and w.loaded:
            out["tts_model"] = w.loaded
    return out


def snapshot() -> str:
    """One line for a job's log: what is on the GPU right now."""
    st = status()
    g = st["gpu"]
    parts = []
    if g:
        parts.append(f"GPU memory {g['vram_used_mb'] / 1024:.1f} of {g['vram_total_mb'] / 1024:.1f} GB in use")
        if g["power_w"] is not None:
            parts.append(f"{g['utilization']}% busy at {g['power_w']:.0f} W")
        if g["temp_c"] is not None:
            parts.append(f"{g['temp_c']} °C")
    parts.append("speech model: " + (st["tts_model"].split("/")[-1] if st["tts_model"] else "none"))
    parts.append("Ollama: " + (", ".join(st["ollama_models"]) or "nothing loaded"))
    return "; ".join(parts)


def heat() -> str:
    """The GPU's temperature and power right now, for the end of a log line.
    Jobs write it after every call to a model: when the machine switches off
    under load, the log is the only record of how hot it was getting."""
    g = status_gpu_only()
    if not g or g["temp_c"] is None:
        return ""
    power = f", {g['power_w']:.0f} W" if g["power_w"] is not None else ""
    return f" GPU {g['temp_c']} °C{power}, {g['vram_used_mb'] / 1024:.1f} GB."
