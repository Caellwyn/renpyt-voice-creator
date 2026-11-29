# Ren'Py Voice Creator

A local web app for adding AI voice-over to Ren'Py games without editing the game's scripts. README.md describes it from a user's side; this file is for working on the code. Notes about one machine or one person's test games belong in `CLAUDE.local.md`, which is not committed.

## Layout
- `backend/`: Python 3.12, FastAPI, managed with uv. Package `voicecreator`:
  - `models.py`, `db.py`: the per-project SQLite database. Each project is a folder under `%USERPROFILE%\RenpyVoiceProjects` (or `RVC_PROJECTS_DIR`), and the folder name is its ID. New tables and columns are added to old databases automatically, and `db.engine_for` runs a few small fixes on opening (approved statuses, statuses saved under an older out-of-date rule, rosters filled from rules); nothing else is migrated.
  - `state.py`: the only place voice rules are resolved and takes are judged out of date. It writes the derived columns `Line.voice_id`, `Line.thought` and `Line.status`. Call `state.recompute` after changing rules or voice versions, and `state.recompute_lines` after changing a line's takes or direction. An approved take stays approved whatever changes. Switching the project's engine changes only new takes: a clip keeps whichever engine made it. When this rule changes, raise `state.STATE_VERSION` so saved statuses are worked out again on opening.
  - `roster.py`: each character's roster, the voices pickers offer them first. Rules never read it; every voice a rule gives a character is kept on their roster, so it can't come off while lines use it.
  - `textrules.py`: pronunciations and skip rules. It writes `Line.spoken` and `Line.skip_reason`; call `textrules.apply` after changing them.
  - `renpy/`: game detection, extraction (`extract.py`, plus `rvc_dialogue.py`, which runs inside older games' Ren'Py), the story walk (`rvc_flow.py`, run inside the game after extraction: the order play reaches labels from `start`, as `Scene.story_order`; best effort, never fails an extraction), text cleanup, and `hook.py` (install, remove, voice pack).
  - `jobs.py`: the job queue. `enqueue` is for GPU work and runs one job at a time; `start` is for work that doesn't need the GPU. A job writes its own log with `ctx.log`; each clip's timing goes there.
  - `gpu.py`: hands the GPU between Ollama and the engine workers so one model is loaded at a time.
  - `engines/`: `registry.py` (what each engine can do), `base.py` (the app's side of a worker), `workers/` (scripts run by path in the engine's own environment; they must not import the app).
  - `generation.py` (design, audition, synth, lab), `annotate.py` (scene direction), `qa.py` (length and Whisper checks), `updates.py` (audio orphaned by a game update), `setup.py` (the setup command, and the machine check with its ready / slow / cannot verdict).
  - `setup_task.py`: running `voicecreator setup` and Ollama's model download from the opening page. Not jobs: jobs live in a project's database, and these run before any project exists.
  - `guide.py`: per-machine flags in `guide.json` beside `settings.json` (the guide's progress, "continue anyway" on a slow machine). Kept apart because the Settings form saves `settings.json` whole.
  - `settings.py`: machine settings in `settings.json` beside the projects.
  - `routes_*.py` and `app.py`: the API. `routes_bulk.py` changes many lines picked on the Script tab; a voice chosen for them rebuilds that speaker's line-range rules in the file, because a narrower rule always beats a wider one.
- `frontend/`: Vite, React 19 and TypeScript, with TanStack Query and TanStack Virtual. Screens are in `src/components/*View.tsx` (the Script tab is `ScriptBrowser.tsx`); `src/tabs.ts` lists them, and `App.tsx` sends links to screens that were merged away (Voices, Review, Lab) to where they went; `src/api.ts` has every call and type; `src/hooks.ts` has the server-sent-events hook and `useStored`, which keeps a screen's state while another tab is open.
  - Cast (`CastView.tsx`) holds the characters, their rosters and the voice editor (`VoiceEditor.tsx`); `VoiceSelect.tsx` is the voice picker that offers a character's own voices first.
  - The Script tab's line panel (`LineDetailPanel.tsx`) widens to take the Lab's variations. Play all asks the server for each next clip (`/lines/next-clip`) rather than paging through rows in the browser.
  - Only one clip plays at a time anywhere (`main.tsx`).
  - The guide (`src/guide.ts`, `components/Guide.tsx`) takes a project with a first scene chosen through its steps. Each step is done when the project shows it (`GET /projects/{id}/guide`, counted in SQL) or the person says they know it; what's learned is kept per machine (`guide.py`). It outlines its target through `data-guide` attributes, and holds directing back (`useGuide(...).directions`) until its chapter, except for anyone who skipped it or has directed before.

## Commands
- **Users:** `Start Voice Creator.bat` (double-click) finds or installs uv, builds the pages if a source checkout lacks them, and runs `uv run voicecreator --open`. Keep it CRLF (`.gitattributes`): cmd misreads labels in LF batch files.
- **Backend:** `cd backend && uv run voicecreator` serves http://127.0.0.1:8765 (`RVC_PORT` changes the port; `--open` opens the browser when ready; a second start while it runs just opens it). Add `--reload` while developing.
- **Release zip:** `python scripts/make_release.py` builds the pages and zips the tracked files plus `frontend/dist` into `release/`.
- **Frontend in development:** `cd frontend && npm run dev` serves http://localhost:5173 and proxies `/api` to port 8765.
- **Frontend build:** `cd frontend && npm run build` writes `frontend/dist/`, which the backend serves at `/`.
- **Backend tests:** `cd backend && uv run pytest`. Set `RVC_TEST_RENPY` to a Ren'Py SDK or any Ren'Py 8 game folder to also run `tests/test_real_renpy.py`, which builds a six-line game on that engine and checks install, voice packs and game updates inside the game's own Ren'Py.
- **Setup check:** `cd backend && uv run voicecreator setup --check` reports what is in place and changes nothing. Without `--check` it builds the engine environments and downloads models.

## Test data
Use games you made or have the right to process. Anything that generates or annotates takes explicit line IDs or a label; never point it at a whole commercial game by default.

## Gotchas learned while building
- **Filter and count lines in SQL, never in Python or the browser.** A large game has 300,000 lines in 60 files with hundreds of speakers.
- **SQLModel refuses datetimes without a timezone.** Use `models.now()`; SQLite hands them back naive, and they are UTC.
- **A direction only makes a take out of date if the take's engine follows instructions** (`engines.registry.uses_instructions`), and only when what the engine would hear changes: `Take.instruction_sent` against `state.instruction_for`, pace included. Emotion and emphasis aren't sent, so they don't count. Base cloning ignores directions.
- **Stop a running backend before `uv add` or `uv sync`:** Windows locks `voicecreator.exe`.
- **Engine workers reply on a duplicate of stdout** and send everything else to stderr, because model libraries print while loading.
- **Clips are loudness-normalised when saved** (`audio.finish`), so installing is a plain copy.
- **A model stays on the GPU until a different one is needed.** Nothing unloads at the end of a job. The automatic Whisper check is the one thing that would swap models behind the user's back, so `generation.queue_check` holds new clips and runs one check after `qa.quiet_seconds` with no speech job queued or running.
- **The director sees one scene at a time.** Anything from outside it has to be written by a person: `Project.story_brief`, `Scene.context`, and each voice's `annotator_brief`. Notes a person wrote (`notes_source == annotate.HUMAN`) replace the model's read-through.
- **Audition and annotation never pick lines from the whole game on their own;** the caller names a scene or lines.
- **Write OGG a second at a time** (`audio.write_ogg`). Handing libsndfile a long clip in one call overflows its stack and kills the backend with no traceback; a 22-second line did this.
- **Generation is held back by the engine's step-by-step loop, not the GPU.** Several lines in one call take about as long as one, so `engines.registry` gives each engine a text budget per call, and `generation.batches` groups lines of similar length, since a call lasts as long as its longest line.
- **Kana in a pronunciation is not reliably better than a respelling.** In an English sentence "りん" was heard by Whisper as "Ling", and plain "Rin" as "Rin".
- **A page can't learn a folder's real path,** so the folder chooser is opened by the backend (`/api/pick-folder`, tkinter in a subprocess).
- **The hook runs at `init 999` and sets `config.has_voice = True`.** A game that shipped without voice sets it False, and Ren'Py then plays no voice file at all.
- **Ren'Py 8 folds a lone say statement into a `TranslateSay` node** with no `.block`; code walking `translator.file_translates` must handle both.
- **Older Ren'Py (met with Doki Doki Literature Club, 6.99.12):**
  - Its Python ships only `.pyo` files, so it is started with `-EO` like the game's own exe (`extract.python_flags`); without it: "No module named site".
  - Its `dialogue` command takes no language argument, and lists lines only from `.rpy` files on disk, so a game shipping `scripts.rpa` exports nothing.
  - Then `renpy/rvc_dialogue.py` runs inside the game's Ren'Py and writes the same rows from every loaded script, plus display names (DynamicCharacter names come from `default` statements).
  - A game that allows one running copy (DDLC does) can't be extracted while it's open.
- **Extraction leaves a `dialogue.tab` that was already in the game folder in place** (refreshed) and removes one it created itself.
- **Running code inside a game's Ren'Py:** put the game folder first on `sys.path` (lib/ holds a partial `renpy` package), and exec the launcher in `__main__`'s namespace (Ren'Py looks up `path_to_common` there; old games lack `runpy`). Commands registered with `renpy.arguments.register_command` run after init, so the store and the hook are set up.

## Gotchas about the speech models
- **The Python package is `qwen_tts`.** Never name a module `qwen_tts.py`; it shadows the package.
- **Qwen install:** `torch==2.8.0+cu128` and `torchaudio` from the cu128 index, then `pip install qwen-tts soundfile`. flash-attn isn't needed. Use bfloat16.
- **8 GB VRAM holds one 1.7B Qwen model at a time,** and Ollama's qwen3.5:9b takes about 5.5 GB.
  - Run `ollama stop <model>` before loading a TTS model.
  - To free a model, every reference to it in the calling scope has to go; a helper that only deletes its own argument frees nothing. Then call `gc.collect()` and `torch.cuda.empty_cache()`.
  - When two models were left loaded, generation silently spilled into system RAM and slowed to a crawl. GPU utilisation read 100% at only 15 W.
- **The Qwen models:**
  - **VoiceDesign** makes a voice from a description, but it drifts between calls.
  - **Base** clones a reference clip consistently, but ignores instructions.
  - **CustomVoice** follows instructions but has only nine built-in speakers.
  - **The speaker-vector transplant** combines Base and CustomVoice: Base extracts the speaker vector, and CustomVoice speaks with it plus an instruction (`engines/workers/qwen_worker.py`). Base vectors match CustomVoice's built-in speaker vectors at cosine 0.94–0.96, so the transplant is in-distribution.
- **The directable engine needs a speaker vector per clip,** made by the Base model (`prepare`). Design jobs make them for their new candidates in one go when the project uses that engine (one model swap, not two per audition); auditions make any that are missing first; promoting copies the candidate's vector to the version, since deleting a version deletes its files.
- **A clone reference's transcript must match the clip exactly,** so each voice has its own reference sentence (`ref_text`). The clone copies the clip's mood, so the sentence should be something that character would say.
- **Ren'Py extraction:** run `<bundled python> <launcher>.py . dialogue None` from the game root. It writes `dialogue.tab` there, works from compiled `.rpyc` and `.rpa` files, and takes about a minute for a large game. Line IDs are the label plus the first 8 hex characters of an md5, with `_N` added for duplicates. A `menu name:` counts as a label.
- **`config.auto_voice` as a function** works in Ren'Py 6.99 and 8.
- **CosyVoice3 was tried and rejected** (weak direction following).
- **Paths often contain spaces** (`C:\Program Files\...`), so always quote them.
