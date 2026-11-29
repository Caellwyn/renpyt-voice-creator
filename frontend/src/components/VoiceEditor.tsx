import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import type { Candidate, Voice, VoiceInput, VoiceVersion } from '../api'
import { formatDate } from '../format'
import { useProjectMutation } from '../hooks'
import { ErrorNote } from './bits'
import DesignPanel, { Auditions, TryAll } from './DesignPanel'

const FIELDS = ['description', 'ref_text', 'annotator_brief', 'notes'] as const
type Field = typeof FIELDS[number]
type SheetValues = Record<Field, string>
type SheetState = 'saved' | 'unsaved' | 'saving' | 'error'
const SAVE_AFTER_MS = 800

/** The character sheet's values, saved by themselves a moment after typing
 *  stops. `flush` saves now and resolves once the server has them, for anything
 *  that reads the sheet from the server, such as designing candidates. */
function useSheet(projectId: string, voice: Voice) {
  const queryClient = useQueryClient()
  const [values, setValues] = useState<SheetValues>(
    () => Object.fromEntries(FIELDS.map((k) => [k, voice[k] ?? ''])) as SheetValues)
  const [state, setState] = useState<SheetState>('saved')
  const [error, setError] = useState<unknown>(null)
  const latest = useRef(values)
  const saved = useRef(values)
  const chain = useRef<Promise<void>>(Promise.resolve())
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const flush = useCallback((): Promise<void> => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = null
    // One save at a time, each sending whatever has changed since the last.
    chain.current = chain.current.catch(() => undefined).then(async () => {
      const changes: VoiceInput = {}
      for (const k of FIELDS) if (latest.current[k] !== saved.current[k]) changes[k] = latest.current[k]
      if (Object.keys(changes).length === 0) return
      setState('saving')
      try {
        await api.updateVoice(projectId, voice.id, changes)
      } catch (e) {
        setError(e)
        setState('error')
        throw e
      }
      saved.current = { ...saved.current, ...changes } as SheetValues
      setState(FIELDS.some((k) => latest.current[k] !== saved.current[k]) ? 'unsaved' : 'saved')
      queryClient.invalidateQueries({ queryKey: ['p', projectId, 'voices'] })
    })
    return chain.current
  }, [projectId, voice.id, queryClient])

  const set = useCallback((k: Field, v: string) => {
    latest.current = { ...latest.current, [k]: v }
    setValues(latest.current)
    setState('unsaved')
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => { flush().catch(() => undefined) }, SAVE_AFTER_MS)
  }, [flush])

  // Leaving the voice, the tab or the page saves what is pending.
  useEffect(() => {
    const now = () => { flush().catch(() => undefined) }
    window.addEventListener('pagehide', now)
    return () => {
      window.removeEventListener('pagehide', now)
      now()
    }
  }, [flush])

  return { values, set, flush, state, error }
}

type SheetHandle = ReturnType<typeof useSheet>

const SHEET_STATE: Record<SheetState, string> = {
  saved: 'Saved. Changes save as you type.', unsaved: 'Saving in a moment…', saving: 'Saving…', error: 'Not saved.',
}

/** The character sheet: what the voice sounds like, and who the character is. */
function Sheet({ sheet }: { sheet: SheetHandle }) {
  const field = (k: Field, label: string, hint: string, rows = 2) => (
    <label>
      {label}
      <textarea rows={rows} value={sheet.values[k]} onChange={(e) => sheet.set(k, e.target.value)}
        onBlur={() => { sheet.flush().catch(() => undefined) }} />
      <small>{hint}</small>
    </label>
  )
  return (
    <div className="sheet">
      {field('description', 'How the voice sounds', 'Used to design reference clips: age, pitch, accent, manner.', 4)}
      {field('ref_text', 'Reference sentence', 'What each designed clip says. Clones copy the clip’s mood, so make it something this character would say.', 3)}
      {field('annotator_brief', 'Who the character is', 'Given to the director model so it understands the character when writing directions.', 4)}
      {field('notes', 'Notes', 'For you. Nothing reads these.', 2)}
      <p className={`small ${sheet.state === 'error' ? 'error' : 'muted'}`} role="status">{SHEET_STATE[sheet.state]}</p>
      {sheet.state === 'error' && <ErrorNote error={sheet.error} />}
    </div>
  )
}

function CandidateRow({ projectId, voice, cand, preferLabel }: {
  projectId: string; voice: Voice; cand: Candidate; preferLabel?: string
}) {
  const [text, setText] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)
  const saveText = useProjectMutation(projectId, (t: string) => api.updateCandidate(projectId, cand.id, t))
  const remove = useProjectMutation(projectId, () => api.deleteCandidate(projectId, cand.id))
  const promote = useProjectMutation(projectId, () => api.promoteCandidate(projectId, cand.id))
  const preview = useQuery({
    queryKey: ['p', projectId, 'promote-preview', voice.id],
    queryFn: () => api.promotePreview(projectId, voice.id),
    enabled: confirming,
  })
  const shownText = text ?? cand.ref_text ?? ''
  const stale = preview.data?.takes_going_stale ?? 0
  const earlier = cand.used_as.filter((n) => !cand.is_current || n !== Math.max(...cand.used_as))
  return (
    <div className={`version ${cand.is_current ? 'current' : ''}`}>
      <div className="version-head">
        <strong>{cand.label}</strong>
        {cand.is_current && <span className="chip chip-voiced">The voice now (v{Math.max(...cand.used_as)})</span>}
        {earlier.length > 0 && <span className="muted small">was {earlier.map((n) => `v${n}`).join(', ')}</span>}
        <span className="muted small">
          {cand.origin === 'designed' ? 'designed' : cand.note} · {formatDate(cand.created_at)}
        </span>
      </div>
      <audio controls preload="none" src={cand.audio} />
      <label className="small">
        What the clip says, word for word
        <textarea rows={2} value={shownText} onChange={(e) => setText(e.target.value)}
          onBlur={() => { if (text !== null && text !== (cand.ref_text ?? '')) saveText.mutate(text) }} />
      </label>
      <Auditions projectId={projectId} voice={voice} cand={cand} preferLabel={preferLabel} />
      {confirming ? (
        <div className="confirm">
          <p>
            Make {cand.label} {voice.name}’s voice?{' '}
            {preview.isPending ? 'Checking what it affects…'
              : stale > 0 ? `${stale.toLocaleString()} existing clips were made with the current version and will show as out of date.`
                : 'No existing clips are affected.'}
          </p>
          <div className="actions">
            <button className="primary" disabled={promote.isPending || preview.isPending}
              onClick={() => promote.mutate(undefined, { onSuccess: () => setConfirming(false) })}>
              Use this voice
            </button>
            <button onClick={() => setConfirming(false)}>Cancel</button>
          </div>
        </div>
      ) : (
        <div className="actions">
          {!cand.is_current && (
            <button onClick={() => setConfirming(true)} disabled={!shownText.trim()}
              title={shownText.trim() ? undefined : 'Write down what the clip says first'}>
              Use as the voice…
            </button>
          )}
          <button className="link" onClick={() => remove.mutate(undefined)} disabled={remove.isPending}
            title={cand.used_as.length ? 'The version made from it keeps its own copy of the clip' : undefined}>
            Discard
          </button>
        </div>
      )}
      {(promote.isError || saveText.isError || remove.isError) && <ErrorNote error={promote.error ?? saveText.error ?? remove.error} />}
    </div>
  )
}

function Upload({ projectId, voice }: { projectId: string; voice: Voice }) {
  const input = useRef<HTMLInputElement>(null)
  const upload = useProjectMutation(projectId, (file: File) => api.uploadCandidate(projectId, voice.id, file, ''))
  return (
    <>
      <input ref={input} type="file" accept=".wav,.flac,.ogg,audio/*" hidden
        onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = '' }} />
      <button onClick={() => input.current?.click()} disabled={upload.isPending}>
        {upload.isPending ? 'Adding…' : 'Add my own clip…'}
      </button>
      {upload.isError && <ErrorNote error={upload.error} />}
    </>
  )
}

function VersionRow({ projectId, voice, ver }: { projectId: string; voice: Voice; ver: VoiceVersion }) {
  const makeCurrent = useProjectMutation(projectId, () => api.makeCurrent(projectId, ver.id))
  const remove = useProjectMutation(projectId, () => api.deleteVersion(projectId, ver.id))
  const outdated = !ver.is_current && ver.selected_takes > 0
  const busy = makeCurrent.isPending || remove.isPending
  return (
    <div className={`version ${ver.is_current ? 'current' : ''}`}>
      <div className="version-head">
        <strong>{voice.name} v{ver.number}</strong>
        {ver.is_current && <span className="chip chip-voiced">In use</span>}
        {ver.candidate_label && <span className="muted small">made from {ver.candidate_label}</span>}
        <span className={outdated ? 'chip chip-stale' : 'muted small'}>
          {ver.selected_takes.toLocaleString()} clips in use{outdated ? ', now out of date' : ''}
        </span>
        <span className="muted small">{formatDate(ver.created_at)}</span>
      </div>
      <audio controls preload="none" src={ver.audio} />
      {ver.ref_text && <p className="small"><span className="muted">Says:</span> {ver.ref_text}</p>}
      {!ver.is_current && (
        <div className="actions">
          <button onClick={() => makeCurrent.mutate(undefined)} disabled={busy}>Go back to this version</button>
          {ver.takes === 0
            ? <button className="link danger" onClick={() => remove.mutate(undefined)} disabled={busy}>Delete</button>
            : <span className="muted small">Kept: {ver.takes.toLocaleString()} clips were made with it.</span>}
        </div>
      )}
      {(makeCurrent.isError || remove.isError) && <ErrorNote error={makeCurrent.error ?? remove.error} />}
    </div>
  )
}

function Rename({ projectId, voice }: { projectId: string; voice: Voice }) {
  const [name, setName] = useState<string | null>(null)
  const save = useProjectMutation(projectId, (n: string) => api.updateVoice(projectId, voice.id, { name: n }))
  if (name === null) return <button className="link" onClick={() => setName(voice.name)}>Rename</button>
  return (
    <form className="rename" onSubmit={(e) => {
      e.preventDefault()
      if (name.trim()) save.mutate(name, { onSuccess: () => setName(null) })
    }}>
      <input value={name} onChange={(e) => setName(e.target.value)} aria-label="New name for the voice" autoFocus />
      <button type="submit" disabled={!name.trim() || save.isPending}>Save</button>
      <button type="button" className="link" onClick={() => setName(null)}>Cancel</button>
      {save.isError && <ErrorNote error={save.error} />}
    </form>
  )
}

/** One voice: its character sheet, the clip it speaks with, and candidates
 *  for a new one. `usedBy` names the other characters it's on the roster of;
 *  `preferLabel` is the scene to try candidates on first; `actions` go in the
 *  header. Key it by the voice's ID: the sheet keeps its own copy while typing. */
export default function VoiceEditor({ projectId, voice, usedBy, preferLabel, actions }: {
  projectId: string; voice: Voice; usedBy?: string; preferLabel?: string; actions?: ReactNode
}) {
  const sheet = useSheet(projectId, voice)
  const remove = useProjectMutation(projectId, () => api.deleteVoice(projectId, voice.id))
  const current = voice.versions.find((v) => v.is_current)
  const earlier = voice.versions.filter((v) => !v.is_current)
  const ready = !!sheet.values.description.trim() && !!sheet.values.ref_text.trim()
  return (
    <section className="voice-detail embedded">
      <header className="voice-head">
        <h2>{voice.name}</h2>
        <Rename projectId={projectId} voice={voice} />
        {current ? <span className="chip chip-voiced">v{current.number}</span> : <span className="chip chip-stale">No reference clip yet</span>}
        <span className="muted small">
          {voice.speakable_lines.toLocaleString()} lines{usedBy ? ` · also used by ${usedBy}` : ''}
        </span>
        {actions}
      </header>
      <div className="voice-columns">
        <div className="voice">
          <h3>Character sheet</h3>
          <Sheet sheet={sheet} />
          {voice.versions.length === 0 && voice.candidates.length === 0 && (
            <button className="link danger" onClick={() => remove.mutate(undefined)} disabled={remove.isPending}>Delete this voice</button>
          )}
          {remove.isError && <ErrorNote error={remove.error} />}
        </div>
        <div className="voice">
          <h3>The voice</h3>
          {current
            ? <VersionRow projectId={projectId} voice={voice} ver={current} />
            : (
              <p className="muted small">
                The reference clip decides how this character sounds in every line, so it's worth taking time over.
                Design a few candidates from the sheet, or add a recording of your own, try them on real lines, and
                choose one.
              </p>
            )}
          {earlier.length > 0 && (
            <details className="earlier">
              <summary>Earlier versions ({earlier.length})</summary>
              {earlier.map((ver) => <VersionRow key={ver.id} projectId={projectId} voice={voice} ver={ver} />)}
            </details>
          )}

          <h3>Candidates</h3>
          <div className="actions">
            <DesignPanel projectId={projectId} voice={voice} ready={ready} beforeRun={sheet.flush} />
            <Upload projectId={projectId} voice={voice} />
          </div>
          <div className="actions">
            <TryAll projectId={projectId} voice={voice} preferLabel={preferLabel} />
          </div>
          {voice.candidates.map((c) => (
            <CandidateRow key={c.id} projectId={projectId} voice={voice} cand={c} preferLabel={preferLabel} />
          ))}
        </div>
      </div>
    </section>
  )
}
