"""The project database: one SQLite file per game project.

Lines carry three derived columns: `voice_id`, `thought` and `status`. They
are a cache of what the voice rules and the staleness rule say, kept in the
table so the script browser can filter, count and page 300,000 lines in SQL.
Only `state.recompute` writes them; call it after changing anything they
depend on.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(timezone.utc)


class Project(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)   # always 1
    name: str
    game_path: str
    renpy_version: Optional[str] = None
    launcher: Optional[str] = None          # relative to game_path
    python_path: Optional[str] = None       # relative to game_path
    extracted_at: Optional[datetime] = None
    default_engine: str = "qwen_customvoice_xvec"
    installed_at: Optional[datetime] = None
    experiment_imported_at: Optional[datetime] = None
    story_brief: Optional[str] = None       # what the director model is told about the whole story
    # Which rule for "out of date" the saved statuses follow (state.STATE_VERSION).
    # 0 in databases from before it existed, so they are brought up to date.
    state_version: int = 0
    first_scene: Optional[str] = None       # the scene chosen to start with; "" when that was put off
    created_at: datetime = Field(default_factory=now)


class Line(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    ident: str = Field(index=True, unique=True)     # Ren'Py's translation ID
    file: str = Field(index=True)
    line_no: int
    label: str = Field(index=True)
    order: int = Field(index=True)                  # position in the whole script
    who: str = Field(index=True)                    # character variable, "" for narration
    raw: str                                        # as written, with text tags
    text: str                                       # tags removed, for display
    spoken: str                                     # what a TTS engine is sent by default
    spoken_override: Optional[str] = None
    emphasis: str = "[]"                            # JSON list of italic/bold words
    skip_reason: Optional[str] = None
    skip_manual: Optional[bool] = None              # the user's own choice, which outlives re-extraction
    has_variable: bool = False
    has_tags: bool = False
    is_extend: bool = False
    multi_speaker: bool = False
    active: bool = True                             # false once a game update removes it
    # Derived; see the module docstring.
    voice_id: Optional[int] = Field(default=None, index=True)
    thought: bool = False
    status: str = Field(default="unvoiced", index=True)


class Scene(SQLModel, table=True):
    label: str = Field(primary_key=True)
    file: str = Field(index=True)
    first_line: int
    notes: Optional[str] = None
    notes_source: Optional[str] = None
    context: Optional[str] = None           # a person's account of where the scene sits in the story
    # Its place in the order play reaches labels from `start` (renpy/rvc_flow.py);
    # None when the walk didn't reach it or couldn't run.
    story_order: Optional[int] = None


class Character(SQLModel, table=True):
    who: str = Field(primary_key=True)
    display_name: Optional[str] = None
    color: Optional[str] = None


class Voice(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    description: Optional[str] = None
    annotator_brief: Optional[str] = None
    notes: Optional[str] = None
    ref_text: Optional[str] = None          # the sentence new candidates are designed to say
    candidates_made: int = 0                # how many candidates it has ever had; numbers them
    # Where its clips go, relative to the project folder. Fixed when the voice is
    # made, so renaming it never moves its files or lands on another voice's.
    folder: Optional[str] = None


class VoiceVersion(SQLModel, table=True):
    """A reference clip and what was made from it. Never edited once created."""
    id: Optional[int] = Field(default=None, primary_key=True)
    voice_id: int = Field(index=True, foreign_key="voice.id")
    number: int
    ref_clip: str                           # relative to the project folder
    ref_text: Optional[str] = None
    design_description: Optional[str] = None
    design_engine: Optional[str] = None
    artifacts: str = "{}"                   # JSON: prepared clone prompts, speaker vectors
    note: Optional[str] = None
    candidate_id: Optional[int] = None      # the candidate it was made from, which may be gone since
    candidate_label: Optional[str] = None   # that candidate's name, kept for when it is
    is_current: bool = False
    created_at: datetime = Field(default_factory=now)


class VoiceCandidate(SQLModel, table=True):
    """A clip that could become a voice's next version: designed by an engine,
    or supplied by the user."""
    id: Optional[int] = Field(default=None, primary_key=True)
    voice_id: int = Field(index=True, foreign_key="voice.id")
    number: Optional[int] = None            # its place among the voice's candidates: "sensei_3"
    file: str                               # relative to the project folder
    ref_text: Optional[str] = None          # must match what the clip says, exactly
    design_description: Optional[str] = None
    design_engine: Optional[str] = None
    origin: str = "designed"                # designed | uploaded | imported
    note: Optional[str] = None
    auditions: str = "[]"                   # JSON: real script lines spoken with this clip
    artifacts: str = "{}"                   # JSON: its speaker vector, once made, for the directable engine
    created_at: datetime = Field(default_factory=now)


class CastVoice(SQLModel, table=True):
    """A voice on a character's roster: one they may speak with (roster.py)."""
    who: str = Field(primary_key=True)          # as in VoiceRule; "" is narration
    voice_id: int = Field(primary_key=True, foreign_key="voice.id")


class VoiceRule(SQLModel, table=True):
    """Gives a character's lines to a voice within a scope. The most specific
    scope wins: lines, then label, then file, then global."""
    id: Optional[int] = Field(default=None, primary_key=True)
    who: str = Field(index=True)
    voice_id: Optional[int] = Field(default=None, foreign_key="voice.id")
    scope: str = "global"                   # global | file | label | lines
    file: Optional[str] = None
    label: Optional[str] = None
    first_line: Optional[int] = None
    last_line: Optional[int] = None
    thought: bool = False                   # narration that is this voice's inner monologue
    note: Optional[str] = None


class Annotation(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    line_id: int = Field(index=True, foreign_key="line.id")
    emotion: Optional[str] = None
    pace: Optional[str] = None
    direction: Optional[str] = None
    emphasis: str = "[]"
    source: str
    hash: str
    is_current: bool = False
    created_at: datetime = Field(default_factory=now)


class Take(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    line_id: int = Field(index=True, foreign_key="line.id")
    file: str                               # relative to the project folder
    voice_version_id: Optional[int] = Field(default=None, foreign_key="voiceversion.id")
    engine: str
    model: Optional[str] = None
    text_sent: str
    instruction_sent: Optional[str] = None
    annotation_hash: Optional[str] = None
    duration: Optional[float] = None
    transcript: Optional[str] = None
    qa_flags: str = "[]"
    loudness: Optional[float] = None        # LUFS as generated, before normalising
    status: str = "candidate"               # candidate | selected | rejected
    approved: bool = False
    source: Optional[str] = None
    # JSON, for a take tried in the Lab: the text, direction, pace, engine and
    # voice version it was asked for, so using it can make them the line's own.
    lab: Optional[str] = None
    created_at: datetime = Field(default_factory=now)


class TextRule(SQLModel, table=True):
    """A project's own rule for text: say a word differently, or skip matching lines."""
    id: Optional[int] = Field(default=None, primary_key=True)
    kind: str                               # say | skip
    pattern: str                            # say: a word or phrase; skip: a regular expression
    replacement: Optional[str] = None       # say: what the engine is given instead


class Job(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    type: str
    params: str = "{}"
    title: str = ""                         # what it is doing, for people
    status: str = "queued"                  # queued | running | paused | done | failed | cancelled
    progress: Optional[float] = None        # 0..1, or None when it can't be measured
    done: Optional[int] = None              # units finished, of `total`
    total: Optional[int] = None
    message: Optional[str] = None
    log: str = ""
    created_at: datetime = Field(default_factory=now)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
