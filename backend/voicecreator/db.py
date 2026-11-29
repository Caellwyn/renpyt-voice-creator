"""Project folders and their databases.

Every project is a folder under the projects root holding `project.db`,
`voices/`, `takes/` and `exports/`. The folder name is the project's ID.
"""
import os
import re
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import event, text
from sqlmodel import Session, SQLModel, create_engine

from . import models  # noqa: F401  (registers the tables)

DB_NAME = "project.db"
SUBDIRS = ("voices", "takes", "exports")

_engines = {}


def projects_root() -> Path:
    """Where projects live. Set RVC_PROJECTS_DIR to use another folder."""
    override = os.environ.get("RVC_PROJECTS_DIR")
    return Path(override) if override else Path.home() / "RenpyVoiceProjects"


def slugify(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return slug or "project"


def project_dir(project_id: str) -> Path:
    if slugify(project_id) != project_id:
        raise KeyError(project_id)
    return projects_root() / project_id


def list_project_ids() -> list[str]:
    root = projects_root()
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if (p / DB_NAME).is_file())


def exists(project_id: str) -> bool:
    try:
        return (project_dir(project_id) / DB_NAME).is_file()
    except KeyError:
        return False


def engine_for(project_id: str, create: bool = False):
    if project_id in _engines:
        return _engines[project_id]
    folder = project_dir(project_id)
    if not create and not (folder / DB_NAME).is_file():
        raise KeyError(project_id)
    for sub in SUBDIRS:
        (folder / sub).mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{(folder / DB_NAME).as_posix()}",
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _record):
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")     # readers keep working during an extraction
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    SQLModel.metadata.create_all(engine)
    _add_missing_columns(engine)
    _settle_approved(engine)
    _refresh_statuses(engine)
    _fill_rosters(engine)
    _pin_voice_folders(engine)
    _engines[project_id] = engine
    return engine


def _add_missing_columns(engine):
    """Bring an older project.db up to the current models. Only additions are
    handled: a new column appears with its default; nothing is dropped or retyped."""
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            have = {row[1] for row in conn.execute(text(f'PRAGMA table_info("{table.name}")'))}
            for column in table.columns:
                if column.name in have:
                    continue
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {column.type.compile(engine.dialect)}'
                default = column.default.arg if column.default is not None and column.default.is_scalar else None
                if default is not None:
                    literal = int(default) if isinstance(default, bool) else default
                    ddl += f" DEFAULT {literal!r}"
                conn.execute(text(ddl))


def _settle_approved(engine):
    """Approval now outranks "out of date" (see state.take_status). Lines saved
    the old way are put right here, since nothing else recomputes on opening."""
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE line SET status = 'approved' WHERE status = 'stale' AND id IN "
            "(SELECT line_id FROM take WHERE status = 'selected' AND approved = 1)"))


def _refresh_statuses(engine):
    """Statuses saved under an older rule for "out of date" are worked out again,
    once, the first time this version opens the project (state.STATE_VERSION).
    A brand-new database has no project row yet and is made current when created."""
    from . import state
    from .models import Project
    with Session(engine, expire_on_commit=False) as s:
        project = s.get(Project, 1)
        if project is None or (project.state_version or 0) >= state.STATE_VERSION:
            return
        state.recompute(s)
        project.state_version = state.STATE_VERSION
        s.add(project)
        s.commit()


def _fill_rosters(engine):
    """Rosters came after rules: put every voice a rule uses on that character's roster."""
    from . import roster
    with engine.begin() as conn:
        roster.fill(conn)


def _pin_voice_folders(engine):
    """Voices made before folders were stored keep the folder named after
    them, so that renaming one later doesn't move where its new clips go."""
    with engine.begin() as conn:
        conn.execute(text("UPDATE voice SET folder = 'voices/' || name WHERE folder IS NULL"))


@contextmanager
def session(project_id: str):
    with Session(engine_for(project_id), expire_on_commit=False) as s:
        yield s


def forget(project_id: str):
    engine = _engines.pop(project_id, None)
    if engine is not None:
        engine.dispose()
