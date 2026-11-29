import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import type { SetupState } from '../api'
import { ErrorNote } from './bits'

type Item = { ok: boolean | 'warn'; label: string; detail?: string; action?: React.ReactNode }

function Row({ item }: { item: Item }) {
  return (
    <li className={item.ok === true ? 'good' : item.ok === 'warn' ? 'warn-text' : 'error'}>
      <span className="mark">{item.ok === true ? '✓' : item.ok === 'warn' ? '!' : '✗'}</span>
      <span>
        <strong>{item.label}</strong>{item.detail && <> · <span className="muted">{item.detail}</span></>}
        {item.action && <div className="actions">{item.action}</div>}
      </span>
    </li>
  )
}

/** Running `voicecreator setup` (with Whisper, if asked), followed as it goes. */
export function SpeechSetup({ onDone, whisper = false }: { onDone: () => void; whisper?: boolean }) {
  const queryClient = useQueryClient()
  const status = useQuery({
    queryKey: ['setup-run'], queryFn: api.setupRunStatus,
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  })
  const start = useMutation({ mutationFn: () => api.setupRun(whisper), onSuccess: (s) => queryClient.setQueryData(['setup-run'], s) })
  const s = status.data
  const finished = s && s.started && !s.running
  useEffect(() => { if (finished) onDone() }, [finished, onDone])
  return (
    <div className="setup-run">
      {s?.running
        ? <p className="small">{whisper ? 'Setting up Whisper…' : 'Setting up… This downloads about 21 GB and can take a long while; you can create a project meanwhile.'}</p>
        : (
          <button className="primary" onClick={() => start.mutate()} disabled={start.isPending}>
            {s?.exit_code ? 'Try setting up again' : whisper ? 'Set up Whisper (about 1 GB)' : 'Set up the speech engines and models (about 21 GB)'}
          </button>
        )}
      {finished && s.exit_code !== 0 && (
        <p className="error small">Setup stopped before it finished. The last lines below say why; trying again picks up where it left off.</p>
      )}
      {s && s.log.length > 0 && (s.running || s.exit_code) ? <pre className="log small">{s.log.join('\n')}</pre> : null}
      {start.isError && <ErrorNote error={start.error} />}
    </div>
  )
}

/** Downloading the director model through Ollama. */
function DirectorDownload({ model, onDone }: { model: string; onDone: () => void }) {
  const queryClient = useQueryClient()
  const status = useQuery({
    queryKey: ['ollama-pull'], queryFn: api.ollamaPullStatus,
    refetchInterval: (q) => (q.state.data?.running ? 1000 : false),
  })
  const start = useMutation({ mutationFn: () => api.ollamaPull(), onSuccess: (s) => queryClient.setQueryData(['ollama-pull'], s) })
  const s = status.data
  const finished = s && s.model && !s.running && !s.error
  useEffect(() => { if (finished) onDone() }, [finished, onDone])
  if (s?.running) {
    const pct = s.total ? Math.round((s.completed / s.total) * 100) : null
    return <p className="small">Downloading {s.model}: {s.status}{pct !== null ? ` (${pct}%)` : ''}</p>
  }
  return (
    <>
      <button onClick={() => start.mutate()} disabled={start.isPending}>Download {model}</button>
      {s?.error && <p className="error small">{s.error}</p>}
    </>
  )
}

function items(d: SetupState, refresh: () => void): Item[] {
  const out: Item[] = []
  const g = d.gpu_info
  out.push(g
    ? { ok: d.verdict.level === 'slow' ? 'warn' : true, label: 'Graphics card', detail: `${g.name}${g.vram_gb ? `, ${g.vram_gb} GB` : ''}` }
    : { ok: false, label: 'Graphics card', detail: 'no NVIDIA card found' })
  if (d.memory_gb !== null) out.push({ ok: d.memory_gb >= 8, label: 'Memory', detail: `${d.memory_gb} GB` })
  for (const sp of d.space) {
    out.push({ ok: sp.free_gb === null || sp.free_gb >= sp.needs_gb, label: `Space for ${sp.what.replace(/^The /, 'the ')}`,
      detail: `needs about ${sp.needs_gb} GB on ${sp.drive}, ${sp.free_gb ?? '?'} GB free` })
  }
  // Whisper is optional: it's set up from Settings when someone wants it.
  const speechReady = Object.values(d.envs).every((e) => e.found || e.optional) && d.models.every((m) => m.found || m.optional)
  out.push({
    ok: speechReady, label: 'Speech engines and models',
    detail: speechReady ? 'in place' : [
      ...Object.entries(d.envs).filter(([, e]) => !e.found && !e.optional).map(([k, e]) => e.managed ? `the ${k} engine` : `the ${k} engine at ${e.python}, which Settings points to`),
      ...d.models.filter((m) => !m.found && !m.optional).map((m) => m.name),
    ].join(', ') + ' missing',
    action: speechReady ? undefined : !d.uv
      ? <span className="small">Install <a href="https://docs.astral.sh/uv/" target="_blank" rel="noreferrer">uv</a> first; it builds the engines.</span>
      : <SpeechSetup onDone={refresh} />,
  })
  const o = d.ollama
  out.push(o.running
    ? { ok: true, label: 'Ollama, which runs the director', detail: o.url }
    : { ok: false, label: 'Ollama, which runs the director', detail: `not answering at ${o.url}`,
      action: <span className="small">Install it from <a href="https://ollama.com" target="_blank" rel="noreferrer">ollama.com</a>, or start it, then check again.</span> })
  if (o.running) {
    out.push({ ok: o.has_model, label: 'The director model', detail: o.model,
      action: o.has_model ? undefined : <DirectorDownload model={o.model} onDone={refresh} /> })
  }
  return out
}

/** Whether this computer can run the app, and one action for each thing missing.
 *  Nothing here stops a project being made: extracting and casting work while
 *  the models download. */
export default function Readiness() {
  const queryClient = useQueryClient()
  const check = useQuery({ queryKey: ['setup-check'], queryFn: api.setupCheck })
  const accept = useMutation({
    mutationFn: () => api.changeGuide({ accepted_slow: true }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['setup-check'] }),
  })
  const d = check.data
  if (check.isError) return <p className="error">Couldn't check this computer: {check.error.message}</p>
  if (!d?.verdict) return <section className="card readiness"><p className="muted">Checking this computer…</p></section>
  const refresh = () => { void check.refetch() }
  const list = items(d, refresh)
  const missing = list.filter((i) => i.ok === false).length
  const level = d.verdict.level
  return (
    <section className={`card readiness ${level}`}>
      {level === 'cannot' ? (
        <>
          <h2>This computer can't run the speech models</h2>
          <ul>{d.verdict.problems.map((p) => <li key={p}>{p}</li>)}</ul>
          <p className="muted small">
            It needs Windows, an NVIDIA graphics card with 8 GB of video memory (less works, slowly, with 16 GB of
            memory), at least 8 GB of memory, and about 30 GB of free disk space.
          </p>
        </>
      ) : level === 'slow' && !d.guide.accepted_slow ? (
        <>
          <h2>This computer will run the speech models slowly</h2>
          <p>{d.verdict.note}</p>
          <div className="actions">
            <button onClick={() => accept.mutate()} disabled={accept.isPending}>Continue anyway</button>
          </div>
        </>
      ) : (
        <h2>{missing === 0 ? 'This computer is ready' : `Getting ready: ${missing} ${missing === 1 ? 'thing' : 'things'} to set up`}</h2>
      )}
      {level === 'slow' && d.guide.accepted_slow && <p className="muted small">{d.verdict.note}</p>}
      <details className="check-details" open={missing > 0 || level === 'cannot'}>
        <summary>What was checked</summary>
        <ul className="check-list">{list.map((i) => <Row key={i.label} item={i} />)}</ul>
        <button className="link" onClick={refresh} disabled={check.isFetching}>{check.isFetching ? 'Checking…' : 'Check again'}</button>
      </details>
    </section>
  )
}
