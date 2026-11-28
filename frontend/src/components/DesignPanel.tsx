import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { Candidate, Voice } from '../api'
import { useActiveJob, useProjectMutation } from '../hooks'
import { ErrorNote, JobProgress } from './bits'

/** Ask the design model for new candidate clips from the voice's description.
 *  `beforeRun` saves the character sheet first, since the job reads it from the server. */
export default function DesignPanel({ projectId, voice, ready, beforeRun }: {
  projectId: string; voice: Voice; ready: boolean; beforeRun: () => Promise<void>
}) {
  const [n, setN] = useState(4)
  const design = useProjectMutation(projectId, () => beforeRun().then(() => api.design(projectId, voice.id, n)))
  const job = useActiveJob(projectId, (j) => j.type === 'design' && j.title.endsWith(` for ${voice.name}`))
  if (job) return <JobProgress job={job} projectId={projectId} />
  return (
    <span className="design">
      <button className="primary" onClick={() => design.mutate(undefined)} disabled={!ready || design.isPending}
        title={ready ? undefined : 'Fill in how the voice sounds and its reference sentence on the character sheet first'}>
        Design candidates
      </button>
      <input type="number" min={1} max={12} value={n} aria-label="How many candidates"
        onChange={(e) => setN(Math.max(1, Math.min(12, Number(e.target.value) || 1)))} />
      {!ready && <span className="muted small">Needs a description and a reference sentence.</span>}
      {design.isError && <ErrorNote error={design.error} />}
    </span>
  )
}

/** Hear a candidate say real lines from a scene of your choosing. */
export function Auditions({ projectId, voice, cand }: { projectId: string; voice: Voice; cand: Candidate }) {
  const [label, setLabel] = useState('')
  const labels = useQuery({
    queryKey: ['p', projectId, 'voice-labels', voice.id],
    queryFn: () => api.voiceLabels(projectId, voice.id),
  })
  const run = useProjectMutation(projectId, (l: string) => api.audition(projectId, cand.id, l, 3))
  const mine = useActiveJob(projectId, (j) => j.type === 'audition' && j.title.startsWith(`Audition ${cand.label} `))
  const any = useActiveJob(projectId, (j) => j.type === 'audition')
  const options = labels.data?.labels ?? []
  const chosen = label || options[0]?.label || ''
  return (
    <div className="auditions">
      {cand.auditions.map((a) => (
        <div key={a.line_id} className="audition">
          <audio controls preload="none" src={a.audio} />
          <span className="small">{a.text}</span>
        </div>
      ))}
      {mine ? <JobProgress job={mine} projectId={projectId} />
        : options.length === 0
          ? <p className="muted small">Give this voice some lines on the Cast tab to try candidates on real dialogue.</p>
          : (
            <div className="actions">
              <button onClick={() => run.mutate(chosen)} disabled={!cand.ref_text || run.isPending || !!any}
                title="Speaks three lines of about a sentence each from the scene you choose">
                Try on 3 lines from
              </button>
              <select value={chosen} onChange={(e) => setLabel(e.target.value)} aria-label="Scene to take lines from">
                {options.map((o) => <option key={o.label} value={o.label}>{o.label} ({o.lines})</option>)}
              </select>
            </div>
          )}
      {run.isError && <ErrorNote error={run.error} />}
    </div>
  )
}
