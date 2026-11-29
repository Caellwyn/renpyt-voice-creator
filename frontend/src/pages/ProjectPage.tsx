import { Fragment, useEffect, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, isActive, speakable, voiced } from '../api'
import { ErrorNote, JobProgress, ProgressBar } from '../components/bits'
import { formatDate } from '../format'
import { TABS, TAB_LABEL } from '../tabs'
import type { Tab } from '../tabs'
import { useJobs, useProjectEvents } from '../hooks'
import InstallView from '../components/InstallView'
import JobsView from '../components/JobsView'
import SettingsView from '../components/SettingsView'
import { DeleteProject, OrphansPanel } from '../components/ProjectExtras'
import CastView from '../components/CastView'
import FirstScene from '../components/FirstScene'
import GuideCard from '../components/Guide'
import ScriptBrowser from '../components/ScriptBrowser'

export default function ProjectPage({ projectId, tab, arg }: { projectId: string; tab: Tab; arg: string | null }) {
  const queryClient = useQueryClient()
  const project = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => api.project(projectId),
    refetchInterval: (q) => q.state.data?.extract_job?.status === 'running' ? 1500 : false,
  })
  useProjectEvents(projectId)
  const active = (useJobs(projectId).data?.jobs ?? []).filter((j) => isActive(j) && j.type !== 'extract')
  const extract = useMutation({
    mutationFn: () => api.extract(projectId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['project', projectId] }),
  })

  // When an extraction finishes, everything read from the project is out of date.
  const jobStatus = project.data?.extract_job?.status
  const lastStatus = useRef(jobStatus)
  useEffect(() => {
    if (lastStatus.current === 'running' && jobStatus && jobStatus !== 'running') {
      queryClient.invalidateQueries({ queryKey: ['p', projectId] })
    }
    lastStatus.current = jobStatus
  }, [jobStatus, projectId, queryClient])

  if (project.isError) {
    return (
      <main className="page">
        <p><a href="#/">← Projects</a></p>
        <ErrorNote error={project.error} />
      </main>
    )
  }
  if (!project.data) return <main className="page"><p className="muted">Loading…</p></main>

  const p = project.data
  const job = p.extract_job
  const running = job?.status === 'running'
  const base = `#/p/${encodeURIComponent(projectId)}`
  const done = voiced(p.counts)

  return (
    <div className="project">
      <header className="project-head">
        <a href="#/" className="back" title="All projects">←</a>
        <div className="project-title">
          <h1>{p.name}</h1>
          <span className="muted small">
            Ren'Py {p.renpy_version ?? '?'} · extracted {formatDate(p.extracted_at)}
          </span>
        </div>
        <nav className="tabs">
          {TABS.map((t) => (
            <a key={t} href={t === 'script' ? base : `${base}/${t}`} className={tab === t ? 'on' : ''}>
              {TAB_LABEL[t]}
              {t === 'jobs' && active.length > 0 && <span className="badge">{active.length}</span>}
            </a>
          ))}
        </nav>
        <div className="project-progress">
          <ProgressBar counts={p.counts} />
          <span className="muted small">
            {done.toLocaleString()} of {speakable(p.counts).toLocaleString()} voiced
            {p.counts.stale ? ` · ${p.counts.stale.toLocaleString()} out of date` : ''}
          </span>
        </div>
        <button onClick={() => extract.mutate()} disabled={running || extract.isPending}
          title="Run the game's Ren'Py again to pick up script changes. Lines are matched by ID, so existing audio stays attached.">
          Extract again
        </button>
      </header>

      {running && job && <div className="banner"><JobProgress job={job} /></div>}
      {active[0] && tab !== 'jobs' && (
        <a className="banner working" href={`${base}/jobs`}>
          <progress value={active[0].progress ?? undefined} max={1} />
          <span>{active[0].title}: {active[0].message}</span>
          {active.length > 1 && <span className="muted"> and {active.length - 1} more waiting</span>}
        </a>
      )}
      {job?.status === 'failed' && (
        <div className="banner banner-bad">
          <strong>Extraction failed.</strong> <span className="pre">{job.message}</span>
        </div>
      )}
      {extract.isError && <div className="banner banner-bad"><ErrorNote error={extract.error} /></div>}
      {p.extracted_at && !running && <OrphansPanel projectId={projectId} />}
      {p.extracted_at && !running && p.first_scene === null && p.voices === 0 && tab !== 'jobs' && tab !== 'settings' && (
        <div className="pad-x"><FirstScene project={p} /></div>
      )}
      {p.extracted_at && !running && (tab === 'cast' || tab === 'script' || tab === 'install') && (
        <div className="pad-x"><GuideCard projectId={projectId} tab={tab} /></div>
      )}

      {/* Choosing a first scene points Cast and Script at it through their stored
          state, which they read when they open: they open again when it changes. */}
      <Fragment key={`first-scene:${p.first_scene ?? ''}`}>
      {tab === 'jobs' ? <JobsView projectId={projectId} />
        : tab === 'settings' ? <SettingsView project={p} />
        : !p.extracted_at
        ? !running && (
          <div className="pad">
            <p className="muted">
              {job?.status === 'failed'
                ? 'No lines yet, because the extraction failed. The Jobs tab has its full log.'
                : 'No lines have been extracted yet.'}
            </p>
            <div className="actions">
              <button className="primary" onClick={() => extract.mutate()} disabled={extract.isPending}>Try extracting again</button>
              <DeleteProject project={p} />
            </div>
          </div>
        )
        : tab === 'install' ? <InstallView projectId={projectId} />
          : tab === 'cast' ? <CastView projectId={projectId} />
            : <ScriptBrowser projectId={projectId} openLine={arg && /^\d+$/.test(arg) ? Number(arg) : undefined} />}
      </Fragment>
    </div>
  )
}
