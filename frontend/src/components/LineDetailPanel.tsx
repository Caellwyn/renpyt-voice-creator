import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { EngineInfo, LineDetail, Speaker, Take, Voice } from '../api'
import { formatDate, speakerName } from '../format'
import { openInCast, useActiveJob, useProjectMutation } from '../hooks'
import { CancelJob, ErrorNote, JobProgress, StatusChip } from './bits'
import { DirectionEditor } from './SceneTools'
import { NewVoiceInline, VoiceOptions } from './VoiceSelect'
import type { MadeVoice } from './VoiceSelect'

type Props = {
  projectId: string
  lineId: number
  voices: Voice[]
  speakers: Record<string, Speaker>
  onClose: () => void
  /** With more room: takes side by side, and variations to try. */
  wide: boolean
  onWide: (wide: boolean) => void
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

type Engines = Record<string, EngineInfo>

function TakeCard({ projectId, take, engines, wide, onLoad }: {
  projectId: string; take: Take; engines: Engines; wide: boolean; onLoad?: () => void
}) {
  const use = useProjectMutation(projectId, () => api.promoteTake(projectId, take.id))
  const act = useProjectMutation(projectId, (action: 'reject' | 'approve' | 'unapprove') =>
    api.takeAction(projectId, take.id, action))
  const remove = useProjectMutation(projectId, () => api.deleteTake(projectId, take.id))
  const selected = take.status === 'selected'
  const tried = take.lab !== null || take.source === 'lab'
  const differs = take.differs
  const follows = engines[take.engine]?.capabilities.includes('instruct')
  // Using a take makes what it was made from the line's own where it can (the
  // server decides): what was tried for a tried take, its direction for any other.
  const [useLabel, useTitle] = tried && (differs.words || differs.direction)
    ? ['Use this one, with its words and direction', 'What you tried becomes the line’s own, so this clip counts as up to date']
    : differs.direction
      ? ['Use this one and its direction', 'It was made with another direction; using it brings that direction back']
      : ['Use this one', undefined]
  return (
    <div className={`take ${take.stale_reasons.length ? 'take-stale' : ''} ${selected ? 'take-selected' : ''}`}>
      <audio controls preload="none" src={take.audio} />
      <p className="small">
        {selected ? <strong>In use</strong> : take.status === 'rejected' ? 'Rejected' : 'Alternative'}
        {take.approved ? ' · approved by you' : take.transcript != null
          ? (take.qa_flags.some((f) => f.kind === 'words') ? ' · Whisper heard other words' : ' · checked by Whisper')
          : ' · not checked'} · {take.voice_version} · {engines[take.engine]?.label ?? take.engine}
        {take.duration != null && ` · ${take.duration.toFixed(1)} s`} · {formatDate(take.created_at)}
        {tried && ' · tried as a variation'}
      </p>
      {(wide || differs.words) && <p className="small">Says: “{take.text_sent}”</p>}
      {take.instruction_sent
        ? <p className="muted small">Directed: {take.instruction_sent}</p>
        : wide && follows && <p className="muted small">No direction</p>}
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
        {!selected && <button onClick={() => use.mutate(undefined)} disabled={use.isPending} title={useTitle}>{useLabel}</button>}
        {selected && !take.approved && <button onClick={() => act.mutate('approve')} disabled={act.isPending}>Approve</button>}
        {take.approved && <button onClick={() => act.mutate('unapprove')} disabled={act.isPending}>Unlock</button>}
        {take.status !== 'rejected' && !take.approved && (
          <button className="link" onClick={() => act.mutate('reject')} disabled={act.isPending}>Reject</button>
        )}
        {onLoad && (
          <button className="link" onClick={onLoad} title="Put what this take was made with into the form below">
            Try again from this
          </button>
        )}
        {!selected && (
          <button className="link danger" onClick={() => remove.mutate(undefined)} disabled={remove.isPending}
            title="Remove this take and its audio for good">
            Delete
          </button>
        )}
      </div>
      {(use.isError || act.isError || remove.isError) && <ErrorNote error={use.error ?? act.error ?? remove.error} />}
    </div>
  )
}

type Form = { text: string; direction: string; pace: string; engine: string; versionId: string; count: number }

/** Takes made with other words, another direction, voice version or engine,
 *  to compare with the line's own. They join its takes; using one keeps what
 *  was tried. */
function Variations({ projectId, d, voices, engines, form, onForm }: {
  projectId: string; d: LineDetail; voices: Voice[]; engines: Engines; form: Form; onForm: (f: Form) => void
}) {
  const run = useProjectMutation(projectId, () => api.lab(projectId, {
    line_id: d.id, text: form.text, direction: form.direction, pace: form.pace, engine: form.engine,
    version_id: Number(form.versionId), count: form.count,
  }))
  const job = useActiveJob(projectId, (j) => j.type === 'lab' && !!j.line_ids?.includes(d.id))
  const busy = useActiveJob(projectId, (j) => j.type === 'lab')
  const follows = engines[form.engine]?.capabilities.includes('instruct')
  const versions = voices.flatMap((v) => v.versions.map((ver) => ({ ver, voice: v })))
  return (
    <section className="variations">
      <h3>Try variations</h3>
      <p className="muted small">
        Make takes with other words, another direction, another voice or engine. They join the takes above, so you can
        compare them; using one makes what you tried the line’s own.
      </p>
      <label className="small">
        Words to say
        <textarea rows={2} value={form.text} onChange={(e) => onForm({ ...form, text: e.target.value })} />
      </label>
      <label className="small">
        Direction
        <textarea rows={2} value={form.direction} disabled={!follows}
          onChange={(e) => onForm({ ...form, direction: e.target.value })} />
        {!follows && <small>This engine ignores directions. Its delivery comes from the reference clip.</small>}
      </label>
      <div className="row">
        <label className="small">
          Pace
          <select value={form.pace} disabled={!follows} onChange={(e) => onForm({ ...form, pace: e.target.value })}>
            <option value="slow">slow</option><option value="normal">normal</option><option value="fast">fast</option>
          </select>
        </label>
        <label className="small">
          Engine
          <select value={form.engine} onChange={(e) => onForm({ ...form, engine: e.target.value })}>
            {Object.entries(engines).map(([k, e]) => <option key={k} value={k}>{e.label}</option>)}
          </select>
        </label>
        <label className="small">
          Voice
          <select value={form.versionId} onChange={(e) => onForm({ ...form, versionId: e.target.value })}>
            {!form.versionId && <option value="">Choose a voice…</option>}
            {versions.map(({ ver, voice }) => (
              <option key={ver.id} value={ver.id}>
                {voice.name} v{ver.number}{ver.is_current ? '' : ' (older)'}{voice.id === d.voice_id ? ' · this line’s voice' : ''}
              </option>
            ))}
          </select>
        </label>
      </div>
      {versions.length === 0 && <p className="error small">No voice has a reference clip yet. Give one a clip on the Cast tab.</p>}
      <div className="actions">
        <button className="primary" onClick={() => run.mutate(undefined)}
          disabled={!form.versionId || !form.text.trim() || run.isPending || !!busy}>
          Make takes
        </button>
        <input type="number" min={1} max={6} value={form.count} aria-label="How many takes"
          onChange={(e) => onForm({ ...form, count: Math.max(1, Math.min(6, Number(e.target.value) || 1)) })} />
      </div>
      {job && <JobProgress job={job} projectId={projectId} />}
      {run.isError && <ErrorNote error={run.error} />}
    </section>
  )
}

export default function LineDetailPanel({ projectId, lineId, voices, speakers, onClose, wide, onWide }: Props) {
  const detail = useQuery({
    queryKey: ['p', projectId, 'line', lineId],
    queryFn: () => api.line(projectId, lineId),
  })
  const project = useQuery({ queryKey: ['project', projectId], queryFn: () => api.project(projectId) })
  const info = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const generate = useProjectMutation(projectId, () => api.generate(projectId, { filter: { line_ids: [lineId] }, which: 'all', check: false }))
  const skip = useProjectMutation(projectId, (s: boolean) => api.updateLine(projectId, lineId, { skip: s }))
  const clear = useProjectMutation(projectId, () => api.deleteUnusedTakes(projectId, lineId))
  // Only this line's own job: Cancel here must never stop a whole scene's voicing.
  const working = useActiveJob(projectId, (j) => j.type === 'synth' && !!j.line_ids?.includes(lineId))
  const [form, setForm] = useState<Form | null>(null)
  const d = detail.data
  const engines: Engines = info.data?.engines ?? {}
  const approved = d?.status === 'approved'
  const refused = generate.data && !generate.data.job
  const unused = d ? d.takes.filter((t) => t.status !== 'selected').length : 0
  const current = d?.annotations.find((a) => a.is_current)
  const ownVersion = voices.find((v) => v.id === d?.voice_id)?.versions.find((v) => v.is_current)
  const shownForm: Form | null = form ?? (d ? {
    text: d.spoken, direction: current?.direction ?? '', pace: current?.pace ?? 'normal',
    engine: project.data?.default_engine ?? Object.keys(engines)[0] ?? '', versionId: String(ownVersion?.id ?? ''), count: 2,
  } : null)
  const load = (t: Take) => setForm({
    text: t.lab?.text ?? t.text_sent, direction: t.lab?.direction ?? t.instruction_sent ?? '',
    pace: t.lab?.pace ?? 'normal', engine: t.engine,
    versionId: t.voice_version_id ? String(t.voice_version_id) : shownForm?.versionId ?? '', count: shownForm?.count ?? 2,
  })
  return (
    <aside className={`detail ${wide ? 'wide' : ''}`}>
      <div className="detail-top">
        <button className="link" onClick={() => onWide(!wide)}
          title={wide ? 'Give the script its room back' : 'Takes side by side, and variations to try'}>
          {wide ? 'Less room' : 'More room for this line'}
        </button>
      </div>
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
          <blockquote>{d.text}</blockquote>
          {!d.skip_reason && <SpokenText key={d.spoken} projectId={projectId} d={d} />}
          {d.emphasis.length > 0 && (
            <p className="small"><span className="muted">Emphasised in the script:</span> {d.emphasis.join(', ')}</p>
          )}
          {d.flags.includes('variable') && !d.spoken_override && (
            <p className="warn small">This line contains a [variable] the game fills in as it runs. Give it fixed wording above, or skip it.</p>
          )}
          {!d.skip_reason && (
            <>
              <h3>Direction</h3>
              <DirectionEditor key={d.annotations[0]?.id ?? 0} projectId={projectId} d={d} />
            </>
          )}

          <LineVoice key={d.id} projectId={projectId} d={d} voices={voices}
            roster={speakers[d.who]?.roster} title={d.who === '' ? 'narration' : speakers[d.who]?.display_name ?? d.who} />
          <p>
            <StatusChip status={d.status} />
            {d.skip_reason && <span className="muted"> {d.skip_reason}</span>}
            {d.flags.map((f) => <span key={f} className="flag">{f}</span>)}
          </p>
          <div className="actions">
            {!d.skip_reason && (
              <button className="primary" onClick={() => generate.mutate(undefined)}
                disabled={generate.isPending || approved || !d.voice_id}
                title={approved ? 'Unlock the approved clip first' : !d.voice_id ? 'Choose who voices this line first' : undefined}>
                {d.takes.length ? 'Make another take' : 'Voice this line'}
              </button>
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
          {refused && <p className="warn small">This line can’t be voiced yet: its voice has no reference clip. Give it one on the Cast tab.</p>}
          {(generate.isError || skip.isError) && <ErrorNote error={generate.error ?? skip.error} />}

          <h3>Takes</h3>
          {d.takes.length === 0 && <p className="muted">No audio yet.</p>}
          <div className={wide ? 'take-grid' : 'take-list'}>
            {d.takes.map((t) => (
              <TakeCard key={t.id} projectId={projectId} take={t} engines={engines} wide={wide}
                onLoad={wide && !d.skip_reason ? () => load(t) : undefined} />
            ))}
          </div>
          {unused > 1 && (
            <p className="small">
              <button className="link danger" disabled={clear.isPending}
                onClick={() => { if (window.confirm(`Delete the ${unused} takes this line isn’t using? Their audio is removed for good.`)) clear.mutate(undefined) }}>
                Delete the {unused} takes not in use
              </button>
            </p>
          )}
          {clear.isError && <ErrorNote error={clear.error} />}

          {wide && !d.skip_reason && shownForm && (
            <Variations projectId={projectId} d={d} voices={voices} engines={engines} form={shownForm} onForm={setForm} />
          )}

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
