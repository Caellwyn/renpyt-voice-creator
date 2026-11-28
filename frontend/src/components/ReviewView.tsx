import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { Line, Status } from '../api'
import { speakerName } from '../format'
import { useActiveJob, useProjectMutation } from '../hooks'
import { ErrorNote, StatusChip } from './bits'

type Show = 'all' | 'flagged' | 'stale'
const SHOW: Record<Show, { label: string; status: Status[] }> = {
  all: { label: 'Everything with audio', status: ['voiced', 'flagged', 'stale', 'approved'] },
  flagged: { label: 'Flagged by a check', status: ['flagged'] },
  stale: { label: 'Out of date', status: ['stale'] },
}

const FLAG_TEXT: Record<string, string> = {
  length: 'odd length', silent: 'silent', words: 'words don’t match',
}

export default function ReviewView({ projectId }: { projectId: string }) {
  const [label, setLabel] = useState('')
  const [show, setShow] = useState<Show>('all')
  const [at, setAt] = useState(0)
  const [playing, setPlaying] = useState(false)
  const audio = useRef<HTMLAudioElement>(null)
  const list = useRef<HTMLDivElement>(null)

  const scenes = useQuery({ queryKey: ['p', projectId, 'review-scenes'], queryFn: () => api.reviewScenes(projectId) })
  const speakers = useQuery({ queryKey: ['p', projectId, 'speakers'], queryFn: () => api.speakers(projectId) })
  const filters = useMemo(() => ({ label: label || undefined, status: SHOW[show].status }), [label, show])
  const lines = useQuery({
    queryKey: ['p', projectId, 'lines', filters, 0],
    queryFn: () => api.lines(projectId, filters, 0),
  })
  const rows = useMemo(() => lines.data?.lines ?? [], [lines.data])
  const speakerInfo = useMemo(
    () => Object.fromEntries((speakers.data?.speakers ?? []).map((s) => [s.who, s])), [speakers.data])
  const current: Line | undefined = rows[Math.min(at, rows.length - 1)]

  const act = useProjectMutation(projectId, ({ line, action }: { line: Line; action: 'approve' | 'unapprove' | 'reject' }) =>
    api.takeAction(projectId, line.take_id!, action))
  const redo = useProjectMutation(projectId, (line: Line) =>
    api.generate(projectId, { filter: { line_ids: [line.id] }, which: 'all', check: false }))
  const check = useProjectMutation(projectId, () => api.qa(projectId, label ? { label } : {}))
  const working = useActiveJob(projectId, (j) => j.type === 'synth' || j.type === 'qa')

  const play = useCallback((index: number) => {
    const line = rows[index]
    if (!line?.audio || !audio.current) return
    setAt(index)
    audio.current.src = line.audio
    audio.current.play().catch(() => setPlaying(false))
    setPlaying(true)
  }, [rows])

  const stop = () => { audio.current?.pause(); setPlaying(false) }

  // Keep the line being played in view.
  useEffect(() => {
    list.current?.querySelector('.review-row.on')?.scrollIntoView({ block: 'nearest' })
  }, [at])

  const onKey = (e: React.KeyboardEvent) => {
    if ((e.target as HTMLElement).closest('select, input, textarea')) return
    const line = current
    const handled = () => e.preventDefault()
    if (e.key === ' ') { handled(); if (playing) stop(); else play(at) }
    else if (e.key === 'ArrowDown') { handled(); setAt(Math.min(at + 1, rows.length - 1)); stop() }
    else if (e.key === 'ArrowUp') { handled(); setAt(Math.max(at - 1, 0)); stop() }
    else if (e.key === 'Enter') { handled(); play(at) }
    else if (line?.take_id && e.key.toLowerCase() === 'a') {
      handled(); act.mutate({ line, action: line.status === 'approved' ? 'unapprove' : 'approve' })
    } else if (line?.take_id && e.key.toLowerCase() === 'x' && line.status !== 'approved') {
      handled(); act.mutate({ line, action: 'reject' })
    } else if (line && e.key.toLowerCase() === 'r' && line.status !== 'approved') { handled(); redo.mutate(line) }
  }

  const sc = scenes.data
  return (
    <div className="review" onKeyDown={onKey} tabIndex={-1}>
      <div className="review-bar">
        <select value={label} onChange={(e) => { setLabel(e.target.value); setAt(0); stop() }} aria-label="Scene">
          <option value="">Every scene</option>
          {sc?.scenes.map((s) => {
            const n = Object.values(s.counts).reduce((a, b) => a + (b ?? 0), 0)
            const attention = (s.counts.flagged ?? 0) + (s.counts.stale ?? 0)
            return <option key={s.label} value={s.label}>{s.label} · {n} clips{attention ? `, ${attention} to look at` : ''}</option>
          })}
        </select>
        <div className="status-filters" role="group" aria-label="Which lines">
          {(Object.keys(SHOW) as Show[]).map((k) => (
            <button key={k} className={`chip ${k === 'all' ? 'chip-voiced' : `chip-${k}`} ${show === k ? 'on' : ''}`}
              aria-pressed={show === k} onClick={() => { setShow(k); setAt(0); stop() }}>
              {SHOW[k].label}
            </button>
          ))}
        </div>
        <button className="primary" onClick={() => (playing ? stop() : play(at))} disabled={rows.length === 0}>
          {playing ? 'Pause' : 'Play from here'}
        </button>
        {sc?.whisper
          ? (
            <button onClick={() => check.mutate(undefined)} disabled={check.isPending || !!working || sc.unchecked === 0}
              title="Whisper listens to each clip and flags ones whose words don’t match the line">
              {sc.unchecked > 0 ? `Check ${sc.unchecked.toLocaleString()} unchecked clips` : 'All clips checked'}
            </button>
          )
          : <span className="muted small">Set up Whisper in Settings to check clips’ words automatically.</span>}
        {working && <span className="muted small">{working.message}</span>}
      </div>
      <p className="keys muted small">
        Space plays and pauses · ↑ ↓ move · Enter plays the line · A approves · X rejects · R makes a new take
      </p>
      {(act.isError || redo.isError || check.isError) && <ErrorNote error={act.error ?? redo.error ?? check.error} />}
      <audio ref={audio} onEnded={() => { if (at + 1 < rows.length) play(at + 1); else setPlaying(false) }} />
      <div className="review-list" ref={list}>
        {rows.map((line, i) => (
          <div key={line.id} className={`review-row ${i === at ? 'on' : ''} ${i === at && playing ? 'playing' : ''}`}
            onClick={() => play(i)}>
            <span className="who">{line.who === '' ? <em>{speakerName(line, speakerInfo)}</em> : speakerName(line, speakerInfo)}</span>
            <span className="review-text">
              {line.text}
              {line.direction && <span className="muted small"> — {line.direction}</span>}
            </span>
            <span className="review-state">
              <StatusChip status={line.status} />
              {line.qa_flags?.map((f) => <span key={f} className="flag bad">{FLAG_TEXT[f] ?? f}</span>)}
            </span>
          </div>
        ))}
        {lines.data && rows.length === 0 && (
          <p className="muted pad">
            {show === 'all' ? 'No lines have audio yet. Voice some on the Script tab.' : 'Nothing here needs a look.'}
          </p>
        )}
        {lines.data && lines.data.total > rows.length && (
          <p className="muted pad">Showing the first {rows.length} of {lines.data.total.toLocaleString()} lines. Choose a scene to narrow it.</p>
        )}
      </div>
    </div>
  )
}
