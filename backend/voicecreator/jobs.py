"""Background jobs.

Two kinds:

* Queued jobs (`enqueue`) run one at a time on a single runner thread, in the
  order they were added, across all projects. Everything that touches the GPU
  goes here, which is what guarantees one model in VRAM at a time.
* Immediate jobs (`start`) get their own thread. They are for work that doesn't
  need the GPU, such as extraction and installing.

Both report into the project's Job table and publish each change to listeners,
so the UI can follow along. Jobs carry on when the browser is closed.
"""
import json
import queue
import threading
import time
import traceback

from sqlmodel import select

from . import db
from .models import Job, now
from .web import iso

ACTIVE = ("queued", "running", "paused")

HANDLERS = {}                                   # job type -> fn(ctx)
_queue: "queue.Queue[tuple[str, int]]" = queue.Queue()
_flags: dict[tuple[str, int], str] = {}         # (project, job) -> "pause" | "cancel"
_running: dict[tuple[str, str], int] = {}       # immediate jobs: (project, type) -> job id
_listeners: dict[str, list[queue.Queue]] = {}
_lock = threading.Lock()
_runner = None


class Cancelled(Exception):
    pass


def handler(job_type: str):
    def register(fn):
        HANDLERS[job_type] = fn
        return fn
    return register


def job_json(job: Job | None, log: bool = False):
    if job is None:
        return None
    out = {"id": job.id, "type": job.type, "status": job.status, "progress": job.progress,
           "message": job.message, "title": job.title, "done": job.done, "total": job.total,
           "created_at": iso(job.created_at), "started_at": iso(job.started_at),
           "finished_at": iso(job.finished_at)}
    # What it is about, so a screen can find its own job without reading titles:
    # the voice or candidate, and the lines when there are only a few.
    params = json.loads(job.params or "{}")
    for key in ("voice_id", "candidate_id"):
        if key in params:
            out[key] = params[key]
    lines = params.get("line_ids") or ([params["line_id"]] if "line_id" in params else [])
    if 0 < len(lines) <= 20:
        out["line_ids"] = lines
    if log:
        out["log"] = job.log
    return out


# --- Listeners (server-sent events) -------------------------------------------

def subscribe(project_id: str) -> queue.Queue:
    q = queue.Queue(maxsize=500)
    with _lock:
        _listeners.setdefault(project_id, []).append(q)
    return q


def unsubscribe(project_id: str, q: queue.Queue):
    with _lock:
        if q in _listeners.get(project_id, []):
            _listeners[project_id].remove(q)


def publish(project_id: str, event: dict):
    with _lock:
        targets = list(_listeners.get(project_id, []))
    for q in targets:
        try:
            q.put_nowait(event)
        except queue.Full:
            pass                # a stalled browser tab; it refetches when it wakes


# --- Reporting ------------------------------------------------------------------

class Reporter:
    """What a job uses to say how it is going, and to hear pause and cancel."""

    def __init__(self, project_id: str, job_id: int, params: dict | None = None):
        self.project_id, self.job_id, self.params = project_id, job_id, params or {}

    def update(self, message=None, progress=..., log=None, **fields):
        with db.session(self.project_id) as s:
            job = s.get(Job, self.job_id)
            if message is not None:
                job.message = message
            if progress is not ...:
                job.progress = progress
            if log:
                stamp = time.strftime("%H:%M:%S")
                job.log = (job.log + f"{stamp}  {log.rstrip()}\n")[-20000:]
            for k, v in fields.items():
                setattr(job, k, v)
            s.add(job)
            s.commit()
            publish(self.project_id, {"job": job_json(job)})

    def log(self, text: str):
        """Add a line to the job's log without changing its message."""
        self.update(log=text)

    def step(self, done: int, total: int, message: str | None = None):
        self.update(message, progress=done / total if total else None, done=done, total=total)

    def changed(self, *line_ids: int):
        """Tell the UI that these lines have new audio or a new status."""
        publish(self.project_id, {"lines": list(line_ids)})

    def checkpoint(self):
        """Call between units of work. Waits here while paused; raises if cancelled."""
        key = (self.project_id, self.job_id)
        paused = False
        while True:
            flag = _flags.get(key)
            if flag == "cancel":
                raise Cancelled()
            if flag != "pause":
                if paused:
                    self.update(status="running")
                return
            if not paused:
                paused = True
                self.update(status="paused")
            time.sleep(0.4)


def _finish(reporter: Reporter, fn):
    key = (reporter.project_id, reporter.job_id)
    try:
        fn(reporter)
        reporter.update(status="done", progress=1.0, finished_at=now())
    except Cancelled:
        reporter.update(message="Cancelled.", status="cancelled", finished_at=now())
    except Exception as exc:
        reporter.update(message=str(exc), log=traceback.format_exc(), status="failed", finished_at=now())
    finally:
        _flags.pop(key, None)
        publish(reporter.project_id, {"refresh": True})


# --- Queued jobs ------------------------------------------------------------------

def enqueue(project_id: str, job_type: str, params: dict, title: str) -> Job:
    global _runner
    with db.session(project_id) as s:
        job = Job(type=job_type, params=json.dumps(params), status="queued", title=title,
                  message="Waiting for its turn.")
        s.add(job)
        s.commit()
        s.refresh(job)
    publish(project_id, {"job": job_json(job)})
    _queue.put((project_id, job.id))
    with _lock:
        if _runner is None or not _runner.is_alive():
            _runner = threading.Thread(target=_run_queue, name="job-runner", daemon=True)
            _runner.start()
    return job


def _run_queue():
    while True:
        project_id, job_id = _queue.get()
        try:
            with db.session(project_id) as s:
                job = s.get(Job, job_id)
                if job is None or job.status != "queued":
                    continue
                job_type, params = job.type, json.loads(job.params)
            reporter = Reporter(project_id, job_id, params)
            if _flags.get((project_id, job_id)) == "cancel":
                reporter.update(message="Cancelled.", status="cancelled", finished_at=now())
                _flags.pop((project_id, job_id), None)
                continue
            reporter.update("Starting…", status="running", started_at=now())
            _finish(reporter, HANDLERS[job_type])
        except Exception:
            traceback.print_exc()       # never let one bad job stop the queue


def control(project_id: str, job_id: int, action: str) -> Job:
    """Pause, resume or cancel a job. Takes effect at the job's next checkpoint."""
    key = (project_id, job_id)
    with db.session(project_id) as s:
        job = s.get(Job, job_id)
        if job is None:
            raise KeyError(job_id)
        if job.status not in ACTIVE:
            return job
        if action == "cancel":
            _flags[key] = "cancel"
            if job.status == "queued":
                job.status, job.message, job.finished_at = "cancelled", "Cancelled.", now()
            else:
                # A job can only stop between clips; say so, or the button looks dead.
                job.message = "Stopping after the clip being made now…"
            s.add(job)
            s.commit()
            publish(project_id, {"job": job_json(job)})
        elif action == "pause":
            _flags[key] = "pause"
        elif action == "resume":
            _flags.pop(key, None)
        return job


# --- Immediate jobs -----------------------------------------------------------------

def start(project_id: str, job_type: str, fn, title: str = "", params: dict | None = None) -> Job:
    """Run fn(reporter) now, in its own thread. One job of a type per project at a time."""
    key = (project_id, job_type)
    with _lock:
        if key in _running:
            with db.session(project_id) as s:
                return s.get(Job, _running[key])
        with db.session(project_id) as s:
            job = Job(type=job_type, params=json.dumps(params or {}), status="running", title=title,
                      message="Starting…", started_at=now())
            s.add(job)
            s.commit()
            s.refresh(job)
        _running[key] = job.id

    reporter = Reporter(project_id, job.id, params)

    def run():
        try:
            _finish(reporter, fn)
        finally:
            with _lock:
                _running.pop(key, None)

    threading.Thread(target=run, name=f"job-{project_id}-{job_type}", daemon=True).start()
    return job


def fail_interrupted(project_id: str):
    """Jobs still marked active when the app starts were cut off by a restart."""
    with db.session(project_id) as s:
        for job in s.exec(select(Job).where(Job.status.in_(ACTIVE))).all():
            job.status, job.finished_at = "failed", now()
            job.message = "Interrupted: the app was closed while this was running."
            s.add(job)
        s.commit()
    # Half-made clips from the job that was cut off.
    tmp = db.project_dir(project_id) / "tmp"
    if tmp.is_dir():
        for leftover in tmp.glob("*.wav"):
            leftover.unlink(missing_ok=True)
