"""The app's side of an engine worker: a long-running subprocess in the
engine's own Python environment, spoken to in JSON lines."""
import json
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

WORKERS_DIR = Path(__file__).resolve().parent / "workers"
START_TIMEOUT = 120


class WorkerError(RuntimeError):
    pass


def explain(error: str) -> str:
    """Put what a few common engine failures mean in front of the error itself."""
    low = error.lower()
    if "out of memory" in low:
        return ("The graphics card ran out of memory. Close other programs that use it (games, other AI tools), "
                "or lower Lines voiced at once in Settings.\n" + error)
    if any(s in low for s in ("no nvidia driver", "cuda is not available", "not compiled with cuda",
                              "found no nvidia", "no cuda gpus")):
        return ("No NVIDIA graphics card or driver could be used. The speech engines need an NVIDIA card "
                "with an up-to-date driver.\n" + error)
    return error


class WorkerProcess:
    def __init__(self, python: str, script: str):
        if not Path(python).is_file():
            raise WorkerError(f"The engine's Python wasn't found at {python}. Check Settings.")
        self.stderr_tail = deque(maxlen=40)
        self.loaded = None                  # the model the worker last reported on the GPU
        self._lock = threading.Lock()       # one command at a time
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(
            [python, "-u", str(WORKERS_DIR / script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", creationflags=flags)
        threading.Thread(target=self._drain, daemon=True).start()
        ready = self._read()
        if not ready.get("ready"):
            raise WorkerError("The engine worker didn't start properly.")

    def _drain(self):
        for line in self.proc.stderr:
            self.stderr_tail.append(line.rstrip())

    def _read(self) -> dict:
        line = self.proc.stdout.readline()
        if not line:
            tail = "\n".join(list(self.stderr_tail)[-8:])
            raise WorkerError(f"The engine worker stopped unexpectedly.\n{tail}".strip())
        return json.loads(line)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def call(self, cmd: str, **args) -> dict:
        """Send one command and wait for its reply. Raises WorkerError on failure."""
        with self._lock:
            try:
                self.proc.stdin.write(json.dumps({"cmd": cmd, **args}) + "\n")
                self.proc.stdin.flush()
            except OSError:
                raise WorkerError("The engine worker has stopped.")
            reply = self._read()
            self.loaded = reply.get("loaded")
        if not reply.get("ok"):
            raise WorkerError(explain(reply.get("error") or "The engine failed without saying why."))
        return reply

    def close(self):
        if not self.alive():
            return
        try:
            self.proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
