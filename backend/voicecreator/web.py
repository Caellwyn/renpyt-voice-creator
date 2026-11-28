"""Helpers shared by the API route modules."""
from datetime import timezone

from fastapi import HTTPException
from fastapi.responses import FileResponse

from . import db


def open_session(project_id: str):
    if not db.exists(project_id):
        raise HTTPException(404, "No such project.")
    return db.session(project_id)


def iso(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:               # SQLite hands times back without a zone; they are UTC
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def project_file(project_id: str, relative: str) -> FileResponse:
    root = db.project_dir(project_id).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "The audio file is missing.")
    return FileResponse(path)


def found(obj, what: str):
    if obj is None:
        raise HTTPException(404, f"No such {what}.")
    return obj


def count(n: int, noun: str) -> str:
    """'1 line', '2,000 lines'."""
    return f"{n:,} {noun}{'' if n == 1 else 's'}"
