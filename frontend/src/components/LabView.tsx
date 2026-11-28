import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { LineDetail, Project, SettingsInfo, Take, Voice } from '../api'
import { formatDate } from '../format'
import { useActiveJob, useProjectMutation } from '../hooks'
import { ErrorNote, JobProgress } from './bits'

type Form = { text: string; instruction: string; engine: string; versionId: string; count: number }

function FindLine({ projectId, onPick }: { projectId: string; onPick: (id: number) => void }) {
  const [q, setQ] = useState('')
  const [search, setSearch] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setSearch(q.trim()), 300)
    return () => clearTimeout(t)
  }, [q])
  const found = useQuery({
    queryKey: ['p', projectId, 'lab-find', search],
    queryFn: () => api.lines(projectId, { status: [], q: search }, 0),
    enabled: search.length > 2,
  })
  return (
    <div className="lab-find">
      <h2>Lab</h2>
      <p>
        Try one line with different wording, directions, engines and voices, and compare the takes side by side.
        Pick a line on the Script tab and choose “Open in the Lab”, or find one here.
      </p>
      <input type="search" placeholder="Find a line by its words" value={q} onChange={(e) => setQ(e.target.value)} />
      <ul className="found">
        {found.data?.lines.slice(0, 12).map((l) => (
          <li key={l.id}>
            <button className="link" onClick={() => onPick(l.id)}>{l.text}</button>
            <span className="muted small"> {l.file.replace(/^game\//, '')}:{l.line_no}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function TakeCard({ projectId, take, onLoad }: { projectId: string; take: Take; onLoad: () => void }) {
  const promote = useProjectMutation(projectId, () => api.promoteTake(projectId, take.id))
  const reject = useProjectMutation(projectId, () => api.takeAction(projectId, take.id, 'reject'))
  const selected = take.status === 'selected'
  return (
    <div className={`take lab-take ${selected ? 'take-selected' : ''}`}>
      <audio controls preload="none" src={take.audio} />
      <p className="small">
        <strong>{selected ? 'In use' : take.status === 'rejected' ? 'Rejected' : 'Take'}</strong>
        {' · '}{take.voice_version} · {take.engine}{take.duration != null && ` · ${take.duration.toFixed(1)} s`}
      </p>
      <p className="small">“{take.text_sent}”</p>
      {take.instruction_sent && <p className="muted small">Directed: {take.instruction_sent}</p>}
      <p className="muted small">{formatDate(take.created_at)}</p>
      <div className="actions">
        {!selected && (
          <button onClick={() => promote.mutate(undefined)} disabled={promote.isPending}
            title="Use this clip for the line, and keep its wording and direction as the line's own">
            Use for the line
          </button>
        )}
        <button className="link" onClick={onLoad}>Load these settings</button>
        {!selected && take.status !== 'rejected' && (
          <button className="link" onClick={() => reject.mutate(undefined)} disabled={reject.isPending}>Reject</button>
        )}
      </div>
      {(promote.isError || reject.isError) && <ErrorNote error={promote.error ?? reject.error} />}
    </div>
  )
}

function Bench({ project, d, voices, info }: { project: Project; d: LineDetail; voices: Voice[]; info: SettingsInfo }) {
  const projectId = project.id
  const own = voices.find((v) => v.id === d.voice_id)
  const current = d.annotations.find((a) => a.is_current)
  const [form, setForm] = useState<Form>({
    text: d.spoken,
    instruction: current?.direction ?? '',
    engine: project.default_engine,
    versionId: String(own?.versions.find((v) => v.is_current)?.id ?? ''),
    count: 2,
  })
  const run = useProjectMutation(projectId, () => api.lab(projectId, {
    line_id: d.id, text: form.text, instruction: form.instruction, engine: form.engine,
    version_id: Number(form.versionId), count: form.count,
  }))
  const job = useActiveJob(projectId, (j) => j.type === 'lab')
  const follows = info.engines[form.engine]?.capabilities.includes('instruct')
  const versions = voices.flatMap((v) => v.versions.map((ver) => ({ ver, voice: v })))

  return (
    <div className="lab">
      <section className="lab-form">
        <p className="muted small">{d.file}:{d.line_no} · {d.label}</p>
        <blockquote>{d.text}</blockquote>
        <label>
          Words to say
          <textarea rows={3} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} />
        </label>
        <label>
          Engine
          <select value={form.engine} onChange={(e) => setForm({ ...form, engine: e.target.value })}>
            {Object.entries(info.engines).map(([k, e]) => <option key={k} value={k}>{e.label}</option>)}
          </select>
          <small>{info.engines[form.engine]?.summary}</small>
        </label>
        <label>
          Direction
          <textarea rows={3} value={form.instruction} disabled={!follows}
            onChange={(e) => setForm({ ...form, instruction: e.target.value })} />
          {!follows && <small>This engine ignores directions. Its delivery comes from the reference clip.</small>}
        </label>
        <label>
          Voice
          <select value={form.versionId} onChange={(e) => setForm({ ...form, versionId: e.target.value })}>
            {!form.versionId && <option value="">Choose a voice…</option>}
            {versions.map(({ ver, voice }) => (
              <option key={ver.id} value={ver.id}>
                {voice.name} v{ver.number}{ver.is_current ? '' : ' (older)'}{voice.id === d.voice_id ? ' · this line’s voice' : ''}
              </option>
            ))}
          </select>
          {versions.length === 0 && <small className="error">No voice has a reference clip yet. Pick one on the Voices tab.</small>}
        </label>
        <div className="actions">
          <button className="primary" onClick={() => run.mutate(undefined)}
            disabled={!form.versionId || !form.text.trim() || run.isPending}>
            Make takes
          </button>
          <input type="number" min={1} max={6} value={form.count} aria-label="How many takes"
            onChange={(e) => setForm({ ...form, count: Math.max(1, Math.min(6, Number(e.target.value) || 1)) })} />
        </div>
        {job && <JobProgress job={job} />}
        {run.isError && <ErrorNote error={run.error} />}
      </section>
      <section className="lab-takes">
        <h3>Takes of this line</h3>
        {d.takes.length === 0 && <p className="muted">None yet. Each run adds takes here to compare.</p>}
        <div className="take-grid">
          {d.takes.map((t) => (
            <TakeCard key={t.id} projectId={projectId} take={t} onLoad={() => setForm({
              ...form, text: t.text_sent, instruction: t.instruction_sent ?? '', engine: t.engine,
              versionId: t.voice_version_id ? String(t.voice_version_id) : form.versionId,
            })} />
          ))}
        </div>
      </section>
    </div>
  )
}

export default function LabView({ project, lineId }: { project: Project; lineId: number | null }) {
  const projectId = project.id
  const open = (id: number) => { window.location.hash = `#/p/${encodeURIComponent(projectId)}/lab/${id}` }
  const detail = useQuery({
    queryKey: ['p', projectId, 'line', lineId],
    queryFn: () => api.line(projectId, lineId!),
    enabled: lineId !== null,
  })
  const voices = useQuery({ queryKey: ['p', projectId, 'voices'], queryFn: () => api.voices(projectId) })
  const info = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  if (lineId === null) return <FindLine projectId={projectId} onPick={open} />
  if (detail.isError) return <div className="pad"><ErrorNote error={detail.error} /></div>
  if (!detail.data || !voices.data || !info.data) return <p className="muted pad">Loading…</p>
  return <Bench key={lineId} project={project} d={detail.data} voices={voices.data.voices} info={info.data} />
}
