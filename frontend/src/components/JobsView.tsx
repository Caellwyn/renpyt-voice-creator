import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, isActive } from '../api'
import type { Job } from '../api'
import { formatDate } from '../format'
import { useJobs, useProjectMutation } from '../hooks'
import { ErrorNote } from './bits'

const STATUS_TEXT: Record<Job['status'], string> = {
  queued: 'Waiting', running: 'Running', paused: 'Paused', done: 'Done', failed: 'Failed', cancelled: 'Cancelled',
}

function shortModel(name: string): string {
  return name.split('/').pop() ?? name
}

function Gpu() {
  const gpu = useQuery({ queryKey: ['gpu'], queryFn: api.gpu, refetchInterval: 3000 })
  const g = gpu.data
  if (!g) return null
  const loaded = [g.tts_model && shortModel(g.tts_model), ...g.ollama_models].filter(Boolean)
  return (
    <section className="card gpu">
      <h2>GPU</h2>
      {g.gpu ? (
        <>
          <p>{g.gpu.name}</p>
          <meter min={0} max={g.gpu.vram_total_mb} value={g.gpu.vram_used_mb}
            high={g.gpu.vram_total_mb * 0.9} optimum={0} />
          <p className="muted small">
            {(g.gpu.vram_used_mb / 1024).toFixed(1)} of {(g.gpu.vram_total_mb / 1024).toFixed(1)} GB of memory in use
            · {g.gpu.utilization}% busy{g.gpu.power_w != null && ` at ${Math.round(g.gpu.power_w)} W`}
            {g.gpu.temp_c != null && ` · ${g.gpu.temp_c} °C`}
          </p>
        </>
      ) : <p className="muted">No NVIDIA GPU was found.</p>}
      <p>{loaded.length ? <>Loaded: <strong>{loaded.join(', ')}</strong></> : <span className="muted">No model is loaded.</span>}</p>
      {loaded.length > 1 && (
        <p className="error">Two models are loaded at once. With 8 GB this pushes work into system memory and slows everything down.</p>
      )}
    </section>
  )
}

function JobRow({ projectId, job }: { projectId: string; job: Job }) {
  const [showLog, setShowLog] = useState(false)
  const control = useProjectMutation(projectId, (action: 'pause' | 'resume' | 'cancel') => api.controlJob(projectId, job.id, action))
  const active = isActive(job)
  const log = useQuery({
    queryKey: ['job-log', projectId, job.id, job.status],
    queryFn: () => api.job(projectId, job.id),
    enabled: showLog,
    refetchInterval: active ? 3000 : false,
  })
  return (
    <li className={`job-row job-${job.status}`}>
      <div className="job-top">
        <strong>{job.title || job.type}</strong>
        <span className={`chip ${job.status === 'failed' ? 'chip-bad' : job.status === 'done' ? 'chip-voiced' : active ? 'chip-approved' : 'chip-skipped'}`}>
          {STATUS_TEXT[job.status]}
        </span>
        <span className="muted small">{formatDate(job.started_at ?? job.created_at)}</span>
        <span className="job-buttons">
          {job.status === 'running' && <button onClick={() => control.mutate('pause')}>Pause</button>}
          {job.status === 'paused' && <button onClick={() => control.mutate('resume')}>Resume</button>}
          {active && (
            <button onClick={() => control.mutate('cancel')} title="Stops after the clip being made now. Clips already made are kept.">
              Cancel
            </button>
          )}
          <button className="link" onClick={() => setShowLog(!showLog)}>{showLog ? 'Hide log' : 'Log'}</button>
        </span>
      </div>
      {active && <progress value={job.progress ?? undefined} max={1} />}
      <p className={job.status === 'failed' ? 'error pre' : 'muted'}>{job.message}</p>
      {showLog && (
        <pre className="log">
          {log.data?.log?.trim() || (log.isPending ? 'Loading…'
            : active ? 'Nothing yet. Each clip is logged as it is made.'
              : 'This job ran before logging was added, or stopped before it did anything.')}
        </pre>
      )}
      {control.isError && <ErrorNote error={control.error} />}
    </li>
  )
}

export default function JobsView({ projectId }: { projectId: string }) {
  const jobs = useJobs(projectId)
  const list = jobs.data?.jobs ?? []
  return (
    <div className="jobs-page">
      <section>
        <h2>Jobs</h2>
        <p className="muted">
          GPU work runs one job at a time, in order, so only one model is ever loaded. Jobs keep going if you close this tab.
        </p>
        {list.length === 0 && <p className="muted">Nothing has run yet.</p>}
        <ul className="job-list">
          {list.map((j) => <JobRow key={j.id} projectId={projectId} job={j} />)}
        </ul>
      </section>
      <Gpu />
    </div>
  )
}
