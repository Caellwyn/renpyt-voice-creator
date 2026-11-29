import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import { useMachineGuide } from '../guide'
import { SpeechSetup } from './Readiness'
import type { Project, SettingsInfo } from '../api'
import { useProjectMutation } from '../hooks'
import { ErrorNote } from './bits'
import { DeleteProject, SetupCheck, TextRules } from './ProjectExtras'

const ENV_LABEL: Record<string, string> = {
  qwen: 'Qwen3-TTS (voice design and generation)',
  whisper: 'Whisper (checks that clips say the right words)',
}

function MachineSettings({ info }: { info: SettingsInfo }) {
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState(info.settings)
  const save = useMutation({
    mutationFn: () => api.saveSettings(draft),
    onSuccess: (data) => queryClient.setQueryData(['settings'], data),
  })
  const dirty = JSON.stringify(draft) !== JSON.stringify(info.settings)
  const ollama = useQuery({ queryKey: ['ollama-models', info.settings.ollama.url], queryFn: api.ollamaModels })
  const models = ollama.data?.models ?? []
  const modelChoices = models.includes(draft.ollama.model) ? models : [draft.ollama.model, ...models]
  return (
    <form className="card settings" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
      <h2>This computer</h2>
      <p className="muted small">Shared by every project. Kept in {info.path}</p>

      <h3>Engine environments</h3>
      <p className="muted small">
        Each engine runs in its own Python environment. Leave a box empty to use the one that
        “uv run voicecreator setup” creates, or point it at an environment you already have.
      </p>
      {Object.keys(draft.envs).map((env) => (
        <label key={env}>
          {ENV_LABEL[env] ?? env}
          <input value={draft.envs[env].python} spellCheck={false} placeholder={info.envs[env]?.python}
            onChange={(e) => setDraft({ ...draft, envs: { ...draft.envs, [env]: { python: e.target.value } } })} />
          <small className={info.envs[env]?.found ? 'good' : 'error'}>
            {info.envs[env]?.found ? 'Found.' : `Not found at ${info.envs[env]?.python}. Run setup, or enter the path to python.exe.`}
          </small>
        </label>
      ))}

      <h3>Director model (Ollama)</h3>
      <div className="row">
        <label>Address
          <input value={draft.ollama.url} spellCheck={false}
            onChange={(e) => setDraft({ ...draft, ollama: { ...draft.ollama, url: e.target.value } })} />
        </label>
        <label>Model
          <select value={draft.ollama.model}
            onChange={(e) => setDraft({ ...draft, ollama: { ...draft.ollama, model: e.target.value } })}>
            {modelChoices.map((m) => (
              <option key={m} value={m}>{m}{models.length > 0 && !models.includes(m) ? ' (not in Ollama)' : ''}</option>
            ))}
          </select>
        </label>
      </div>
      <p className={`small ${ollama.data?.error ? 'error' : 'muted'}`}>
        {ollama.data?.error ?? 'This model reads each scene and writes the directions. Any model you have pulled into Ollama is listed; '
          + 'to try another, pull or create it in Ollama and it appears here. Lines already directed keep their directions until you redo them.'}
        {' '}<button type="button" className="link" onClick={() => ollama.refetch()}>Refresh the list</button>
      </p>

      <h3>Audio</h3>
      <div className="row">
        <label>Loudness target (LUFS)
          <input type="number" step={0.5} min={-30} max={-10} value={draft.audio.target_lufs}
            onChange={(e) => setDraft({ ...draft, audio: { target_lufs: Number(e.target.value) } })} />
          <small>Every new clip is set to this level. Existing clips keep the level they were made at.</small>
        </label>
        <label>Language spoken
          <input value={draft.language} onChange={(e) => setDraft({ ...draft, language: e.target.value })} />
        </label>
      </div>

      <h3>Speed</h3>
      <div className="row">
        <label>Lines voiced at once
          <input type="number" min={1} max={8} step={1} value={draft.generation.lines_at_once}
            onChange={(e) => setDraft({ ...draft, generation: { lines_at_once: Math.max(1, Math.min(8, Number(e.target.value) || 1)) } })} />
          <small>
            A voicing job hands the engine this many lines in one go. On an 8 GB GPU, 4 is about three times
            faster than 1; more than 6 overflows the memory and is slower than 1. Set it to 1 if clips
            made together ever sound worse than clips made alone.
          </small>
        </label>
      </div>

      <h3>Checks</h3>
      <label className="check">
        <input type="checkbox" checked={draft.qa.auto}
          onChange={(e) => setDraft({ ...draft, qa: { ...draft.qa, auto: e.target.checked } })} />
        Have Whisper check the clips of a voicing run by itself
      </label>
      <WhisperSetup />
      <p className="muted small">
        Off by default. Whisper listens for the wrong words, so it can catch a clip that is badly broken (garbled,
        silent, a line skipped), but it can't judge delivery, misses some broken clips, and flags names and stretched
        words that are fine. Listening is the real check; this helps most with long runs you don't listen to straight
        away. When on, new clips wait and one check covers them all once no voicing has been asked for for the time
        below, since Whisper has to replace the speech model on the GPU. You can also check a scene when you like,
        from the Voice step on the Script tab. A voiced line shows ? until it has been checked, ✓ once Whisper has
        heard the right words, and ✓✓ once you approve it.
      </p>
      <div className="row">
        <label>Seconds without voicing before the check runs
          <input type="number" min={5} step={5} value={draft.qa.quiet_seconds} disabled={!draft.qa.auto}
            onChange={(e) => setDraft({ ...draft, qa: { ...draft.qa, quiet_seconds: Number(e.target.value) } })} />
        </label>
      </div>
      <div className="row">
        <label>Whisper model
          <input value={draft.qa.whisper_model} spellCheck={false}
            onChange={(e) => setDraft({ ...draft, qa: { ...draft.qa, whisper_model: e.target.value } })} />
          <small>A faster-whisper size such as small, or a Hugging Face ID such as openai/whisper-large-v2.</small>
        </label>
        <label>Flag a clip when this share of its words is wrong
          <input type="number" step={0.05} min={0.05} max={1} value={draft.qa.max_word_error_rate}
            onChange={(e) => setDraft({ ...draft, qa: { ...draft.qa, max_word_error_rate: Number(e.target.value) } })} />
        </label>
      </div>

      <div className="actions">
        <button type="submit" className="primary" disabled={!dirty || save.isPending}>Save</button>
        {dirty && <button type="button" onClick={() => setDraft(info.settings)}>Discard changes</button>}
      </div>
      {save.isError && <ErrorNote error={save.error} />}
    </form>
  )
}

/** Whisper is optional: offered here, where checking clips is switched on. */
function WhisperSetup() {
  const check = useQuery({ queryKey: ['setup-check'], queryFn: api.setupCheck })
  const w = check.data?.envs?.whisper
  if (!check.data || !w || (w.found && check.data.models.every((m) => m.found || !m.optional))) return null
  return (
    <div className="setup-run">
      <p className="muted small">Whisper isn't set up yet. It's only needed for checking clips.</p>
      <SpeechSetup whisper onDone={() => { void check.refetch() }} />
    </div>
  )
}

/** The guide that walks a first scene through: switch it back on, from the start. */
function GuideSettings() {
  const { flags, change } = useMachineGuide()
  if (!flags) return null
  return (
    <section className="card settings">
      <h2>Guide</h2>
      <p className="muted small">
        The guide walks through a first scene, from giving characters voices to hearing them in the game, and steps
        back once you know each part. {flags.off ? 'It is switched off.' : `You've done ${flags.learned.length} of its steps.`}
      </p>
      <button onClick={() => change({ off: false, forget: true })}>Show the guide again</button>
    </section>
  )
}

function ProjectSettings({ project, info }: { project: Project; info: SettingsInfo }) {
  const update = useProjectMutation(project.id, (engine: string) => api.updateProject(project.id, { default_engine: engine }))
  return (
    <section className="card settings">
      <h2>This project</h2>
      <h3>Engine</h3>
      {Object.entries(info.engines).map(([key, engine]) => (
        <label key={key} className="radio">
          <input type="radio" name="engine" checked={project.default_engine === key} disabled={update.isPending}
            onChange={() => update.mutate(key)} />
          <span>
            <strong>{engine.label}</strong><br />
            <span className="muted">{engine.summary}</span>
          </span>
        </label>
      ))}
      <p className="muted small">
        New clips are made with this engine. Clips you already have stay as they are, whichever engine made them,
        so you can switch back and forth. The first clip after a switch waits a few seconds while the other model loads.
      </p>
      {update.isError && <ErrorNote error={update.error} />}
      <h3>Folders</h3>
      <dl className="facts">
        <dt>Game</dt><dd>{project.game_path}</dd>
        <dt>Project</dt><dd>{project.folder}</dd>
      </dl>
      <h3>Delete</h3>
      <p className="muted small">
        Removes this project’s folder: its clips, reference clips, voice packs and settings. The game is not touched,
        and audio already installed into it stays until you remove it on the Install tab.
      </p>
      <DeleteProject project={project} />
    </section>
  )
}

export default function SettingsView({ project }: { project: Project }) {
  const info = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  if (info.isError) return <div className="pad"><ErrorNote error={info.error} /></div>
  if (!info.data) return <p className="muted pad">Loading…</p>
  return (
    <div className="settings-page">
      <ProjectSettings project={project} info={info.data} />
      <TextRules projectId={project.id} />
      <SetupCheck />
      <GuideSettings />
      <MachineSettings key={JSON.stringify(info.data.settings)} info={info.data} />
    </div>
  )
}
