import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { AnnotatePlan, BulkAction, GeneratePlan, Speaker, Voice } from '../api'
import { openInCast, useActiveJob, useProjectMutation } from '../hooks'
import { CancelJob, ErrorNote, JobProgress } from './bits'
import { NewVoiceInline, VoiceOptions } from './VoiceSelect'
import { FirstTimeNote } from './Guide'
import type { MadeVoice } from './VoiceSelect'

/** Voicing this many lines or more at once counts as a voicing run, which
 *  Whisper checks afterwards. Fewer are retries the person will listen to. */
const CHECKED_FROM = 10

const LEFT_OUT: Record<string, string> = {
  skipped: 'skipped', no_voice: 'with no voice', no_reference: 'whose voice has no reference clip',
  approved: 'approved (unlock them first)',
}

const DONE: Record<BulkAction, string> = {
  voice: 'given the new voice', approve: 'approved', unapprove: 'unlocked', reject: 'had their clip rejected',
  skip: 'set not to be voiced', unskip: 'set to be voiced again', clear_takes: '',
}

type Props = {
  projectId: string
  ids: number[]
  voices: Voice[]
  speakers: Record<string, Speaker>
  onClear: () => void
  /** False while the guide hasn't reached directing yet. */
  directions?: boolean
}

function plural(n: number, one: string, many = `${one}s`) {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`
}

/** What can be done to many lines at once. Shown in place of the line panel
 *  while more than one line is selected. */
export default function BulkPanel({ projectId, ids, voices, speakers, onClear, directions = true }: Props) {
  const [voice, setVoice] = useState('')
  const [thought, setThought] = useState<boolean | null>(null)
  const [said, setSaid] = useState<string | null>(null)
  const [made, setMade] = useState<MadeVoice | null>(null)
  const rules = useQuery({ queryKey: ['p', projectId, 'rules'], queryFn: () => api.rules(projectId) })
  // Who speaks the chosen lines: their own voices are offered first.
  const whoQuery = useQuery({ queryKey: ['p', projectId, 'speakers-of', ids], queryFn: () => api.speakersOf(projectId, ids) })
  const who = whoQuery.data?.who ?? []
  const roster = [...new Set(who.flatMap((w) => speakers[w]?.roster ?? []))]
  const only = who.length === 1 ? who[0] : null
  const onlyTitle = only === null ? '' : only === '' ? 'narration' : speakers[only]?.display_name ?? only
  // Narration given to the voice that reads all narration is a narrator, not a thought.
  const narrator = rules.data?.rules.find((r) => r.who === '' && r.scope === 'global')?.voice_id ?? null
  const isThought = thought ?? (voice !== '' && voice !== 'cast' && voice !== 'nobody' && Number(voice) !== narrator)

  const act = useProjectMutation(projectId, (a: { action: BulkAction; voice?: string; thought?: boolean }) =>
    api.bulk(projectId, { line_ids: ids, ...a }))
  const run = (action: BulkAction, extra: { voice?: string; thought?: boolean } = {}) =>
    act.mutate({ action, ...extra }, {
      onSuccess: (r) => {
        const left = Object.entries(r.left_alone).map(([why, n]) => `${plural(n, 'line')} ${why}`)
        const done = action === 'clear_takes'
          ? `Deleted ${plural(r.changed, 'take')}.`
          : action === 'voice' && voice !== 'cast' && voice !== 'nobody'
            ? `${plural(r.changed, 'line')} ${DONE[action]}. Clips made with another voice are now out of date; Voice them again below.`
            : `${plural(r.changed, 'line')} ${DONE[action]}.`
        setSaid(left.length ? `${done} Left alone: ${left.join('; ')}.` : done)
      },
    })

  const checked = ids.length >= CHECKED_FROM
  const generate = useProjectMutation(projectId, () =>
    api.generate(projectId, { filter: { line_ids: ids }, which: 'all', check: checked }))
  const voiceAgain = () => generate.mutate(undefined, {
    onSuccess: (r) => setSaid(describePlan(r.plan, !!r.job, checked)),
  })
  const working = useActiveJob(projectId, (j) => j.type === 'synth')

  // Directing them: asked first, with how many lines and scenes, since the
  // director reads each of their scenes whole.
  const project = useQuery({ queryKey: ['project', projectId], queryFn: () => api.project(projectId) })
  const info = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const follows = directions && !!project.data && !!info.data?.engines[project.data.default_engine]?.capabilities.includes('instruct')
  const [directPlan, setDirectPlan] = useState<AnnotatePlan | null>(null)
  const askDirect = useProjectMutation(projectId, () => api.annotate(projectId, { line_ids: ids, dry_run: true }))
  const direct = useProjectMutation(projectId, () => api.annotate(projectId, { line_ids: ids }))
  const directing = useActiveJob(projectId, (j) => j.type === 'annotate')
  const busy = act.isPending || generate.isPending || askDirect.isPending || direct.isPending

  return (
    <aside className="detail bulk">
      <button className="close" onClick={onClear} aria-label="Clear the selection">×</button>
      <p className="speaker">{plural(ids.length, 'line')} selected</p>
      <FirstTimeNote id="bulk">
        <p className="small">
          Everything in this panel acts on all the selected lines at once: who voices them, their directions,
          voicing them again, approving them, and leaving them silent. It's the quick way to fix a run of lines,
          such as narration that belongs to a character.
        </p>
      </FirstTimeNote>
      <p className="muted small">
        Click a line to pick just that one. Shift-click picks every line between, Ctrl-click adds or removes one,
        and Ctrl+A picks every line the filters show. Esc clears the selection.
      </p>

      <h3>Who voices them</h3>
      <div className="line-voice">
        <label className="small">
          Voiced by
          <select value={voice} disabled={busy} onChange={(e) => { setVoice(e.target.value); setThought(null); setMade(null) }}>
            <option value="">Choose…</option>
            <option value="cast">Whoever the cast says (undo line-by-line choices)</option>
            <VoiceOptions voices={voices} roster={roster} />
            <option value="nobody">Nobody (leave them silent)</option>
            {only !== null && <option value="new">New voice for {onlyTitle}…</option>}
          </select>
        </label>
        {voice === 'new' && only !== null && (
          <NewVoiceInline projectId={projectId} who={only} title={onlyTitle} onCancel={() => setVoice('')}
            onMade={(v) => { setMade(v); setVoice(String(v.id)) }} />
        )}
        {made && (
          <p className="small">
            Made {made.name}. Apply it to these lines below, then give it a reference clip on
            the <button className="link" onClick={() => openInCast(projectId, only ?? '', made.id)}>Cast tab</button>.
          </p>
        )}
        {voice !== '' && voice !== 'new' && voice !== 'cast' && voice !== 'nobody' && (
          <label className="check small">
            <input type="checkbox" checked={isThought} disabled={busy} onChange={(e) => setThought(e.target.checked)} />
            Narration among them is this character’s inner thought
          </label>
        )}
        <div className="actions">
          <button className="primary" disabled={busy || voice === '' || voice === 'new'}
            onClick={() => run('voice', { voice, thought: isThought })}>
            Apply to {plural(ids.length, 'line')}
          </button>
        </div>
        <p className="muted small">
          This is the same as choosing a voice in each line’s panel. The Cast tab still decides every other line.
        </p>
      </div>

      {follows && (
        <>
          <h3>Their directions</h3>
          {directing ? <JobProgress job={directing} projectId={projectId} /> : directPlan ? (
            <div className="step-confirm">
              {directPlan.lines === 0
                ? <strong>None of these lines can be given a new direction.</strong>
                : (
                  <span>
                    Direct <strong>{plural(directPlan.lines, 'line')}</strong>
                    {directPlan.scenes > 1 && <> in {plural(directPlan.scenes, 'scene')}</>} with {directPlan.model}?
                    The director reads each whole scene first, so this takes a moment for every scene.
                  </span>
                )}
              {!!directPlan.kept && (
                <p className="muted small">
                  {plural(directPlan.kept, 'line')} you directed yourself {directPlan.kept === 1 ? 'keeps its direction' : 'keep their directions'}.
                </p>
              )}
              <span className="actions">
                {directPlan.lines > 0 && (
                  <button className="primary" disabled={busy}
                    onClick={() => direct.mutate(undefined, { onSuccess: () => setDirectPlan(null) })}>
                    Start directing
                  </button>
                )}
                <button onClick={() => setDirectPlan(null)}>Cancel</button>
              </span>
            </div>
          ) : (
            <div className="actions">
              <button disabled={busy} onClick={() => askDirect.mutate(undefined, { onSuccess: (r) => setDirectPlan(r.plan) })}
                title="The director writes a new direction for each of these lines, reading each scene whole. Directions you wrote are kept.">
                Direct these…
              </button>
            </div>
          )}
          {(askDirect.isError || direct.isError) && <ErrorNote error={askDirect.error ?? direct.error} />}
        </>
      )}

      <h3>Their clips</h3>
      <div className="actions">
        <button className="primary" disabled={busy} onClick={voiceAgain}
          title={checked ? 'Whisper checks the new clips once voicing stops for a while'
            : `Not sent to Whisper: you’ll listen to them. ${CHECKED_FROM} lines or more are checked.`}>
          Voice them again
        </button>
        <button disabled={busy} onClick={() => run('approve')}>Approve</button>
        <button disabled={busy} onClick={() => run('unapprove')}>Unlock</button>
        <button disabled={busy} onClick={() => run('reject')}
          title="Stop using the clip each line has now. The line shows as needing a voice.">
          Reject the clips in use
        </button>
      </div>
      <div className="actions">
        <button className="link" disabled={busy} onClick={() => run('skip')}>Don’t voice these lines</button>
        <button className="link" disabled={busy} onClick={() => run('unskip')}>Voice them after all</button>
        <button className="link danger" disabled={busy}
          onClick={() => {
            if (window.confirm(`Delete every take these ${ids.length.toLocaleString()} lines aren’t using? Their audio is removed for good.`)) run('clear_takes')
          }}>
          Delete the takes not in use
        </button>
      </div>

      {busy && <p className="muted small">Working…</p>}
      {said && !busy && <p className="small">{said}</p>}
      {working && (
        <p className="muted small working-line">
          {working.title}: {working.message} <CancelJob key={working.id} projectId={projectId} job={working} />
        </p>
      )}
      {(act.isError || generate.isError) && <ErrorNote error={act.error ?? generate.error} />}
    </aside>
  )
}

function describePlan(plan: GeneratePlan, queued: boolean, checked: boolean): string {
  const left = Object.entries(plan.left_out).map(([k, n]) => `${(n ?? 0).toLocaleString()} ${LEFT_OUT[k] ?? k}`)
  const out = queued
    ? `Voicing ${plural(plan.lines, 'line')}, about ${Math.max(1, Math.round(plan.estimated_minutes))} min.`
      + (checked ? ' Whisper checks them afterwards.' : ' They won’t be sent to Whisper.')
    : 'None of these lines can be voiced.'
  return left.length ? `${out} Left out: ${left.join(', ')}.` : out
}
