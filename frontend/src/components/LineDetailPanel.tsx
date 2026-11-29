import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { LineDetail, Speaker, Take, Voice } from '../api'
import { formatDate, speakerName } from '../format'
import { openInCast, useActiveJob, useProjectMutation } from '../hooks'
import { CancelJob, ErrorNote, StatusChip } from './bits'
import { DirectionEditor } from './SceneTools'
import { NewVoiceInline, VoiceOptions } from './VoiceSelect'
import type { MadeVoice } from './VoiceSelect'

type Props = {
  projectId: string
  lineId: number
  voices: Voice[]
  speakers: Record<string, Speaker>
  onClose: () => void
}

/** Who voices this one line. The cast decides by default; choosing here makes
 *  a rule for just this line, which wins over every wider rule. The speaker's
 *  own voices are offered first, and a new one can be made for them here. */
function LineVoice({ projectId, d, voices, roster, title }: {
  projectId: string; d: LineDetail; voices: Voice[]; roster?: number[]; title: string
}) {
  const [creating, setCreating] = useState(false)
  const [made, setMade] = useState<MadeVoice | null>(null)
  const own = d.own_rule
  const rule = { who: d.who, scope: 'lines' as const, file: d.file, first_line: d.line_no, last_line: d.line_no }
  const set = useProjectMutation(projectId, (v: { voice: string; thought: boolean }) =>
    v.voice === ''
      ? (own ? api.deleteRule(projectId, own.id) : Promise.resolve(null))
      : api.saveRule(projectId, { ...rule, voice_id: v.voice === 'nobody' ? null : Number(v.voice), thought: v.thought }))
  const value = !own ? '' : own.voice_id === null ? 'nobody' : String(own.voice_id)
  const castVoice = voices.find((v) => v.id === d.voice_id)?.name
  const thought = own?.thought ?? d.who === ''
  return (
    <div className="line-voice">
      <label className="small">
        Voiced by
        <select value={creating ? 'new' : value} disabled={set.isPending}
          onChange={(e) => {
            if (e.target.value === 'new') { setCreating(true); return }
            setCreating(false)
            set.mutate({ voice: e.target.value, thought })
          }}>
          <option value="">{own ? 'Whoever the cast says' : `${castVoice ?? 'Nobody yet'} (from the cast)`}</option>
          <VoiceOptions voices={voices} roster={roster} suffix={own ? '' : ' (this line only)'} />
          <option value="nobody">Nobody (leave this line silent)</option>
          <option value="new">New voice for {title}…</option>
        </select>
      </label>
      {creating && (
        <NewVoiceInline projectId={projectId} who={d.who} title={title} onCancel={() => setCreating(false)}
          onMade={(v) => {
            setCreating(false)
            setMade(v)
            // A character's first voice speaks all their lines already; a later one is for this line.
            if (!v.assigned) set.mutate({ voice: String(v.id), thought })
          }} />
      )}
      {made && (
        <p className="small">
          Made {made.name}{made.assigned ? `, ${title}’s voice everywhere` : ' for this line'}. It needs a reference clip
          before it can speak: <button className="link" onClick={() => openInCast(projectId, d.who, made.id)}>set it up on the Cast tab</button>.
        </p>
      )}
      {own && d.who === '' && own.voice_id !== null && (
        <label className="check small">
          <input type="checkbox" checked={own.thought} disabled={set.isPending}
            onChange={(e) => set.mutate({ voice: value, thought: e.target.checked })} />
          This is the character’s inner thought
        </label>
      )}
      {own && <p className="muted small">Set for this line only. The Cast tab sets whole scenes and characters.</p>}
      {set.isPending && <p className="muted small">Updating the cast…</p>}
      {set.isError && <ErrorNote error={set.error} />}
    </div>
  )
}

function SpokenText({ projectId, d }: { projectId: string; d: LineDetail }) {
  const [draft, setDraft] = useState<string | null>(null)
  const save = useProjectMutation(projectId, (text: string) => api.updateLine(projectId, d.id, { spoken_override: text }))
  if (draft === null) {
    return (
      <p className="small">
        <span className="muted">{d.spoken_override ? 'Spoken as (your wording):' : 'Spoken as:'}</span> {d.spoken}{' '}
        <button className="link" onClick={() => setDraft(d.spoken)}>Change</button>
      </p>
    )
  }
  return (
    <form className="spoken" onSubmit={(e) => { e.preventDefault(); save.mutate(draft, { onSuccess: () => setDraft(null) }) }}>
      <label className="small">
        What the engine should say for this line
        <textarea rows={3} value={draft} onChange={(e) => setDraft(e.target.value)} />
      </label>
      <p className="muted small">
        Use this for words it mispronounces or a [variable] it can’t know. The game’s text is not changed.
      </p>
      <div className="actions">
        <button type="submit" disabled={save.isPending}>Save</button>
        {d.spoken_override && (
          <button type="button" onClick={() => save.mutate('', { onSuccess: () => setDraft(null) })}>Use the script’s words</button>
        )}
        <button type="button" onClick={() => setDraft(null)}>Cancel</button>
      </div>
      {save.isError && <ErrorNote error={save.error} />}
    </form>
  )
}

function TakeCard({ projectId, take }: { projectId: string; take: Take }) {
  const act = useProjectMutation(projectId, (action: 'select' | 'reject' | 'approve' | 'unapprove') =>
    api.takeAction(projectId, take.id, action))
  const remove = useProjectMutation(projectId, () => api.deleteTake(projectId, take.id))
  const selected = take.status === 'selected'
  return (
    <div className={`take ${take.stale_reasons.length ? 'take-stale' : ''} ${selected ? 'take-selected' : ''}`}>
      <audio controls preload="none" src={take.audio} />
      <p className="small">
        {selected ? <strong>In use</strong> : take.status === 'rejected' ? 'Rejected' : 'Alternative'}
        {take.approved ? ' · approved by you' : take.transcript != null
          ? (take.qa_flags.some((f) => f.kind === 'words') ? ' · Whisper heard other words' : ' · checked by Whisper')
          : ' · not checked'} · {take.voice_version} · {take.engine}
        {take.duration != null && ` · ${take.duration.toFixed(1)} s`} · {formatDate(take.created_at)}
        {take.source && ` · from the ${take.source}`}
      </p>
      {take.instruction_sent && <p className="muted small">Directed: {take.instruction_sent}</p>}
      {take.stale_reasons.length > 0 && (
        <ul className="reasons">{take.stale_reasons.map((r) => <li key={r.kind}>{r.detail}</li>)}</ul>
      )}
      {take.qa_flags.length > 0 && (
        <ul className="reasons flags">{take.qa_flags.map((f) => <li key={f.kind}>{f.detail}</li>)}</ul>
      )}
      {take.transcript && take.qa_flags.some((f) => f.kind === 'words') && (
        <p className="muted small">Heard: “{take.transcript}”</p>
      )}
      <div className="actions">
        {!selected && <button onClick={() => act.mutate('select')} disabled={act.isPending}>Use this one</button>}
        {selected && !take.approved && <button onClick={() => act.mutate('approve')} disabled={act.isPending}>Approve</button>}
        {take.approved && <button onClick={() => act.mutate('unapprove')} disabled={act.isPending}>Unlock</button>}
        {take.status !== 'rejected' && !take.approved && (
          <button className="link" onClick={() => act.mutate('reject')} disabled={act.isPending}>Reject</button>
        )}
        {!selected && (
          <button className="link danger" onClick={() => remove.mutate(undefined)} disabled={remove.isPending}
            title="Remove this take and its audio for good">
            Delete
          </button>
        )}
      </div>
      {(act.isError || remove.isError) && <ErrorNote error={act.error ?? remove.error} />}
    </div>
  )
}

export default function LineDetailPanel({ projectId, lineId, voices, speakers, onClose }: Props) {
  const detail = useQuery({
    queryKey: ['p', projectId, 'line', lineId],
    queryFn: () => api.line(projectId, lineId),
  })
  const generate = useProjectMutation(projectId, () => api.generate(projectId, { filter: { line_ids: [lineId] }, which: 'all', check: false }))
  const skip = useProjectMutation(projectId, (s: boolean) => api.updateLine(projectId, lineId, { skip: s }))
  const clear = useProjectMutation(projectId, () => api.deleteUnusedTakes(projectId, lineId))
  const working = useActiveJob(projectId, (j) => j.type === 'synth')
  const d = detail.data
  const approved = d?.status === 'approved'
  const refused = generate.data && !generate.data.job
  const unused = d ? d.takes.filter((t) => t.status !== 'selected').length : 0
  return (
    <aside className="detail">
      <button className="close" onClick={onClose} aria-label="Close line details">×</button>
      {detail.isError && <ErrorNote error={detail.error} />}
      {d && (
        <>
          <p className="muted small">{d.file}:{d.line_no} · {d.ident}</p>
          <p className="speaker">
            {speakerName(d, speakers)}
            {d.who && <span className="muted"> ({d.who})</span>}
            {d.thought && <span className="muted"> · inner thought</span>}
          </p>
          <LineVoice key={d.id} projectId={projectId} d={d} voices={voices}
            roster={speakers[d.who]?.roster} title={d.who === '' ? 'narration' : speakers[d.who]?.display_name ?? d.who} />
          <blockquote>{d.text}</blockquote>
          {!d.skip_reason && <SpokenText key={d.spoken} projectId={projectId} d={d} />}
          {d.emphasis.length > 0 && (
            <p className="small"><span className="muted">Emphasised in the script:</span> {d.emphasis.join(', ')}</p>
          )}
          <p>
            <StatusChip status={d.status} />
            {d.skip_reason && <span className="muted"> {d.skip_reason}</span>}
            {d.flags.map((f) => <span key={f} className="flag">{f}</span>)}
          </p>
          {d.flags.includes('variable') && !d.spoken_override && (
            <p className="warn small">This line contains a [variable] the game fills in as it runs. Give it fixed wording above, or skip it.</p>
          )}
          <div className="actions">
            {!d.skip_reason && (
              <button className="primary" onClick={() => generate.mutate(undefined)}
                disabled={generate.isPending || approved || !d.voice_id}
                title={approved ? 'Unlock the approved clip first' : !d.voice_id ? 'Choose who voices this line first' : undefined}>
                {d.takes.length ? 'Make another take' : 'Voice this line'}
              </button>
            )}
            {!d.skip_reason && (
              <a className="button" href={`#/p/${encodeURIComponent(projectId)}/lab/${d.id}`}>Open in the Lab</a>
            )}
            {d.skip_reason
              ? <button onClick={() => skip.mutate(false)} disabled={skip.isPending}>Voice this line after all</button>
              : <button className="link" onClick={() => skip.mutate(true)} disabled={skip.isPending}>Don’t voice this line</button>}
          </div>
          {working && (
            <p className="muted small working-line">
              {working.title}: {working.message} <CancelJob key={working.id} projectId={projectId} job={working} />
            </p>
          )}
          {refused && <p className="warn small">This line can’t be voiced yet: its voice has no reference clip. Pick one on the Voices tab.</p>}
          {(generate.isError || skip.isError) && <ErrorNote error={generate.error ?? skip.error} />}

          <h3>Direction</h3>
          <DirectionEditor key={d.annotations[0]?.id ?? 0} projectId={projectId} d={d} />


          <h3>Audio</h3>
          {d.takes.length === 0 && <p className="muted">No audio yet.</p>}
          {d.takes.map((t) => <TakeCard key={t.id} projectId={projectId} take={t} />)}
          {unused > 1 && (
            <p className="small">
              <button className="link danger" disabled={clear.isPending}
                onClick={() => { if (window.confirm(`Delete the ${unused} takes this line isn’t using? Their audio is removed for good.`)) clear.mutate(undefined) }}>
                Delete the {unused} takes not in use
              </button>
            </p>
          )}
          {clear.isError && <ErrorNote error={clear.error} />}

          {d.scene.notes && (
            <details>
              <summary>Director's notes for “{d.scene.label}”</summary>
              <p className="small">{d.scene.notes}</p>
              <p className="muted small">{d.scene.notes_source}</p>
            </details>
          )}
        </>
      )}
    </aside>
  )
}
