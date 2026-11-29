import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, speakable, voiced } from '../api'
import type { AnnotatePlan, Counts, GeneratePlan, LineFilters } from '../api'
import { useActiveJob, useProjectMutation, useSpeechReady } from '../hooks'
import { ErrorNote, JobProgress } from './bits'

const LEFT_OUT: Record<string, string> = {
  skipped: 'skipped', no_voice: 'with no voice assigned', no_reference: 'whose voice has no reference clip yet',
  approved: 'approved and locked',
}

type Which = 'todo' | 'all'
type Scope = { file?: string; label?: string }
type VoiceAsk = { which: Which; include: boolean }
type Asked =
  | { step: 'direct'; redo: boolean; plan: AnnotatePlan }
  | { step: 'voice'; ask: VoiceAsk; plan: GeneratePlan }

/** The two steps of voicing a scene, in order: direct it, then voice it.
 *
 *  Directions come first because the engine acts on them, and a clip made
 *  without one has to be made again. So the step that is due is the one that
 *  stands out, and asking to voice lines that have no direction says so and
 *  offers to direct them instead. Every action asks first with how many lines
 *  and how long, because one click can queue hours of work. */
export default function GenerateBar({ projectId, filters, scope, counts, onBrief, directions = true }: {
  projectId: string; filters: LineFilters; scope: Scope; counts: Counts; onBrief: () => void
  /** False while the guide hasn't reached directing yet: voicing then doesn't push for directions. */
  directions?: boolean
}) {
  const [asked, setAsked] = useState<Asked | null>(null)
  const filter = { ...filters, status: filters.status.length ? filters.status : undefined }
  const target = scope.label ? { label: scope.label } : { file: scope.file }
  const what = scope.label ? 'this scene' : 'this file'

  const status = useQuery({
    queryKey: ['p', projectId, 'direction-status', scope],
    queryFn: () => api.directionStatus(projectId, scope),
    enabled: !!scope.file,
  })
  // Which engine makes new clips. Kept here, where voicing happens: switching
  // changes only new clips, and the first one waits while the other model loads.
  const project = useQuery({ queryKey: ['project', projectId], queryFn: () => api.project(projectId) })
  const info = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const setEngine = useProjectMutation(projectId, (engine: string) => api.updateProject(projectId, { default_engine: engine }))
  const engine = project.data?.default_engine ?? ''
  const speech = useSpeechReady()
  const directing = useActiveJob(projectId, (j) => j.type === 'annotate')
  const voicing = useActiveJob(projectId, (j) => j.type === 'synth')
  const checking = useActiveJob(projectId, (j) => j.type === 'qa')
  // Clips here that Whisper hasn't heard yet. The automatic check covers voicing
  // runs; this is for clips voiced one at a time, or with the check switched off.
  const scopeFilter = scope.label ? { label: scope.label } : scope.file ? { file: scope.file } : {}
  const unchecked = useQuery({
    queryKey: ['p', projectId, 'unchecked', scope],
    queryFn: () => api.qa(projectId, scopeFilter, true),
  })
  const check = useProjectMutation(projectId, () => api.qa(projectId, scopeFilter))

  const askDirect = useMutation({
    mutationFn: (redo: boolean) => api.annotate(projectId, { ...target, redo, dry_run: true }),
    onSuccess: (r, redo) => setAsked({ step: 'direct', redo, plan: r.plan }),
  })
  const askVoice = useMutation({
    mutationFn: ({ which, include }: VoiceAsk) =>
      api.generate(projectId, { filter, which, include_ignoring: include, dry_run: true }),
    onSuccess: (r, ask) => setAsked({ step: 'voice', ask, plan: r.plan }),
  })
  const direct = useProjectMutation(projectId, (redo: boolean) => api.annotate(projectId, { ...target, redo }))
  const voice = useProjectMutation(projectId, ({ which, include }: VoiceAsk) =>
    api.generate(projectId, { filter, which, include_ignoring: include }))
  const error = askDirect.error ?? askVoice.error ?? direct.error ?? voice.error ?? check.error

  const st = status.data
  const usesDirections = (st?.uses_directions ?? true) && directions
  const undirected = st ? st.speakable - st.directed : 0
  const directDue = !!scope.file && usesDirections && undirected > 0
  const total = speakable(counts)
  const done = voiced(counts)

  let confirm = null
  if (asked?.step === 'direct') {
    const { plan, redo } = asked
    confirm = (
      <div className="step-confirm">
        {plan.lines === 0
          ? <strong>Every line in {what} already has a direction.</strong>
          : (
            <span>
              Direct <strong>{plan.lines.toLocaleString()} lines</strong>
              {plan.scenes > 1 && <> in {plan.scenes.toLocaleString()} scenes</>} with {plan.model}?
              The model reads each whole scene first, then writes a direction for every line.
            </span>
          )}
        <label className="check">
          <input type="checkbox" checked={redo} onChange={(e) => askDirect.mutate(e.target.checked)} />
          Redo lines already directed (never ones you edited)
        </label>
        <p className="small">
          The model knows only what is in the scene. Before it starts you can tell it about the story and where this
          scene sits, or write the scene notes yourself.{' '}
          <button className="link" onClick={onBrief}>Tell the director more first</button>
        </p>
        <span className="actions">
          {plan.lines > 0 && (
            <button className="primary" disabled={direct.isPending}
              onClick={() => direct.mutate(redo, { onSuccess: () => setAsked(null) })}>
              Start directing
            </button>
          )}
          <button onClick={() => setAsked(null)}>Cancel</button>
        </span>
      </div>
    )
  } else if (asked?.step === 'voice') {
    const { plan, ask } = asked
    const left = Object.entries(plan.left_out).map(([k, n]) => `${n.toLocaleString()} ${LEFT_OUT[k] ?? k}`)
    const minutes = plan.estimated_minutes < 1 ? 'a minute' : `${Math.round(plan.estimated_minutes).toLocaleString()} minutes`
    const undirected = usesDirections ? plan.undirected : 0
    const start = (
      <button className={undirected > 0 ? undefined : 'primary'} disabled={voice.isPending}
        onClick={() => voice.mutate(ask, { onSuccess: () => setAsked(null) })}>
        {undirected > 0 ? 'Voice them without directions' : 'Start voicing'}
      </button>
    )
    confirm = (
      <div className="step-confirm">
        {plan.lines === 0 ? <strong>None of these lines can be voiced yet.</strong> : (
          <span>
            Voice <strong>{plan.lines.toLocaleString()} lines</strong> with {plan.engine_label}, about {minutes}?
          </span>
        )}
        {left.length > 0 && <span className="muted small"> Left out: {left.join(', ')}.</span>}
        {plan.ignoring_direction > 0 && (
          <label className="check">
            <input type="checkbox" checked={ask.include} disabled={askVoice.isPending}
              onChange={(e) => askVoice.mutate({ ...ask, include: e.target.checked })} />
            Also redo {plan.ignoring_direction.toLocaleString()} lines whose clips were made by an engine that
            ignores directions, though they have a direction now
          </label>
        )}
        {plan.lines > 0 && undirected > 0 && (
          <p className="warn">
            <strong>{plan.undirected.toLocaleString()} of them have no direction yet.</strong>{' '}
            This engine acts on directions; without one a line is read plainly, and directing it later
            makes its clip out of date.
          </p>
        )}
        <span className="actions">
          {plan.lines > 0 && undirected > 0 && scope.file && (
            <button className="primary" disabled={askDirect.isPending} onClick={() => askDirect.mutate(false)}>
              Direct them first…
            </button>
          )}
          {plan.lines > 0 && start}
          <button onClick={() => setAsked(null)}>Cancel</button>
        </span>
        {plan.lines > 0 && undirected > 0 && !scope.file && (
          <p className="muted small">Choose a file or a scene on the left to direct it.</p>
        )}
      </div>
    )
  }

  return (
    <div className="steps-bar">
      {info.data && project.data && (
        <div className="engine-pick">
          <label className="small">
            Voice with{' '}
            <select value={engine} disabled={setEngine.isPending} onChange={(e) => setEngine.mutate(e.target.value)}>
              {Object.entries(info.data.engines).map(([k, e]) => <option key={k} value={k}>{e.label}</option>)}
            </select>
          </label>
          <span className="muted small">
            {info.data.engines[engine]?.summary} Switching keeps the clips you have; the first new clip waits a few
            seconds while the other model loads.
          </span>
        </div>
      )}
      <div className="steps">
        {usesDirections && (
          <div className={`step ${directDue ? 'due' : ''}`}>
            <span className="step-n">1</span>
            <div>
              <strong>Direct</strong>
              <span className="muted small">
                {!scope.file ? ' Choose a file or scene to direct it.'
                  : st ? ` ${st.directed.toLocaleString()} of ${st.speakable.toLocaleString()} lines have a direction.` : ' '}
              </span>
              <div className="actions">
                {directing ? <JobProgress job={directing} projectId={projectId} /> : (
                  <button className={directDue ? 'primary' : undefined} data-guide="direct" disabled={!scope.file || askDirect.isPending}
                    onClick={() => askDirect.mutate(false)}
                    title="The director model reads the whole scene, writes notes on it, then directs each line with the scene in mind">
                    {undirected === 0 && scope.file && st ? `Direct ${what} again…` : `Direct ${what}…`}
                  </button>
                )}
              </div>
            </div>
          </div>
        )}
        {usesDirections && <span className="step-arrow" aria-hidden="true">→</span>}
        <div className={`step ${directDue ? '' : 'due'}`}>
          {usesDirections && <span className="step-n">2</span>}
          <div>
            <strong>Voice</strong>
            <span className="muted small"> {done.toLocaleString()} of {total.toLocaleString()} lines have audio.</span>
            <div className="actions">
              {voicing && <JobProgress job={voicing} projectId={projectId} />}
              <button className={directDue ? undefined : 'primary'} data-guide="voice-missing" onClick={() => askVoice.mutate({ which: 'todo', include: false })} disabled={askVoice.isPending || !speech}
                title="Unvoiced and out-of-date lines among those shown">
                Voice what’s missing…
              </button>
              <button onClick={() => askVoice.mutate({ which: 'all', include: false })} disabled={askVoice.isPending || !speech}
                title="Make new clips for every line shown, except approved ones">
                Redo all shown…
              </button>
              {checking ? <JobProgress job={checking} projectId={projectId} />
                : unchecked.data?.whisper && unchecked.data.clips > 0 && (
                  <button className="link" onClick={() => check.mutate(undefined)} disabled={check.isPending || !!voicing}
                    title="Whisper listens to each clip and flags the ones where it hears different words">
                    Check {unchecked.data.clips.toLocaleString()} unchecked {unchecked.data.clips === 1 ? 'clip' : 'clips'}
                  </button>
                )}
            </div>
          </div>
        </div>
      </div>
      {usesDirections && scope.file && st && st.directed > 0 && !asked && (
        <p className="muted small">
          Read the directions in the last column before voicing. Click a line to change its direction; yours are never overwritten.
        </p>
      )}
      {st && !st.uses_directions && (
        <p className="muted small">{st.engine_label} ignores directions, so there is nothing to direct. Choose the directable voice above to direct lines.</p>
      )}
      {!speech && <p className="warn small">The speech models aren't set up yet, so nothing can be voiced. The opening page shows what's missing.</p>}
      {confirm}
      {error && <ErrorNote error={error} />}
    </div>
  )
}
