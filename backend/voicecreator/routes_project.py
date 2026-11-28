"""Game updates, text rules and the setup check."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlmodel import select

from . import setup, state, textrules, updates
from .models import Line, TextRule
from .web import count, found, open_session

app_router = APIRouter(prefix="/api")
router = APIRouter(prefix="/api/projects/{project_id}")


@app_router.get("/setup/check")
def setup_check():
    data = setup.check()
    return {**data, "report": setup.report(data)}


# --- After a game update ---------------------------------------------------------

@router.get("/update/orphans")
def list_orphans(project_id: str):
    with open_session(project_id) as s:
        return {"orphans": updates.orphans(s)}


class CarryBody(BaseModel):
    from_line_id: int
    to_line_id: int


@router.post("/update/carry")
def carry(project_id: str, body: CarryBody):
    with open_session(project_id) as s:
        old, new = found(s.get(Line, body.from_line_id), "line"), found(s.get(Line, body.to_line_id), "line")
        if old.active or not new.active:
            raise HTTPException(400, "Audio is carried from a removed line to one that is in the game.")
        updates.carry_over(s, old.id, new.id)
    return {"ok": True}


class ArchiveBody(BaseModel):
    line_ids: list[int]


@router.post("/update/archive")
def archive(project_id: str, body: ArchiveBody):
    with open_session(project_id) as s:
        n = sum(updates.archive(s, project_id, line_id) for line_id in body.line_ids)
    return {"archived": n, "message": f"Archived {count(n, 'clip')}."}


# --- Text rules --------------------------------------------------------------------

class TextRuleBody(BaseModel):
    kind: str
    pattern: str
    replacement: str | None = None


def _changed(s) -> int:
    """Apply the rules to every line and refresh statuses. Returns how many lines changed."""
    n = textrules.apply(s)
    s.commit()
    if n:
        state.recompute(s)
    return n


@router.get("/text-rules")
def list_text_rules(project_id: str):
    with open_session(project_id) as s:
        rules = s.exec(select(TextRule).order_by(TextRule.kind, TextRule.id)).all()
        return {"rules": [{"id": r.id, "kind": r.kind, "pattern": r.pattern, "replacement": r.replacement}
                          for r in rules]}


@router.post("/text-rules")
def add_text_rule(project_id: str, body: TextRuleBody):
    try:
        textrules.validate(body.kind, body.pattern)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if body.kind == "say" and not (body.replacement or "").strip():
        raise HTTPException(400, "Write how the word should be said.")
    with open_session(project_id) as s:
        s.add(TextRule(kind=body.kind, pattern=body.pattern.strip(),
                       replacement=(body.replacement or "").strip() or None))
        s.flush()
        return {"lines_changed": _changed(s)}


@router.delete("/text-rules/{rule_id}")
def delete_text_rule(project_id: str, rule_id: int):
    with open_session(project_id) as s:
        s.delete(found(s.get(TextRule, rule_id), "rule"))
        s.flush()
        return {"lines_changed": _changed(s)}
