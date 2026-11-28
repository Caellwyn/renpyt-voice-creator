import { useMutation } from '@tanstack/react-query'
import type { Counts, Job, Status } from '../api'
import { api, STATUS_LABEL, speakable, voiced } from '../api'

export function StatusChip({ status }: { status: Status }) {
  return <span className={`chip chip-${status}`}>{STATUS_LABEL[status]}</span>
}

/** How much of a file or label is voiced. Skipped lines aren't part of the job. */
export function ProgressBar({ counts }: { counts: Counts }) {
  const total = speakable(counts)
  if (total === 0) return <span className="bar bar-empty" title="Nothing to voice here" />
  const done = voiced(counts)
  const stale = counts.stale ?? 0
  const title = `${done.toLocaleString()} of ${total.toLocaleString()} voiced`
    + (stale ? `, ${stale.toLocaleString()} out of date` : '')
  return (
    <span className="bar" title={title}>
      <span className="bar-done" style={{ width: `${(done / total) * 100}%` }} />
      <span className="bar-stale" style={{ width: `${(stale / total) * 100}%` }} />
    </span>
  )
}

/** Stops a job. It can only stop between clips, so the one being made finishes first. */
export function CancelJob({ projectId, job }: { projectId: string; job: Job }) {
  const cancel = useMutation({ mutationFn: () => api.controlJob(projectId, job.id, 'cancel') })
  return (
    <button onClick={(e) => { e.preventDefault(); e.stopPropagation(); cancel.mutate() }} disabled={cancel.isPending || cancel.isSuccess}
      title="Stops after the clip being made now. Clips already made are kept.">
      {cancel.isSuccess ? 'Stopping…' : 'Cancel'}
    </button>
  )
}

/** A running job's bar and message. Give it the project to offer a Cancel button. */
export function JobProgress({ job, projectId }: { job: Job; projectId?: string }) {
  return (
    <div className="job">
      <progress value={job.progress ?? undefined} max={1} />
      <span>{job.message}</span>
      {projectId && <CancelJob key={job.id} projectId={projectId} job={job} />}
    </div>
  )
}

export function ErrorNote({ error }: { error: unknown }) {
  return <p className="error" role="alert">{error instanceof Error ? error.message : String(error)}</p>
}
