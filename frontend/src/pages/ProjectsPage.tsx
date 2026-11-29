import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, speakable } from '../api'
import type { Project } from '../api'
import { ErrorNote, JobProgress, ProgressBar } from '../components/bits'
import { formatDate } from '../format'
import Readiness from '../components/Readiness'

function useDebounced<T>(value: T, ms: number): T {
  const [slow, setSlow] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setSlow(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return slow
}

function NewProject() {
  const [path, setPath] = useState('')
  const [name, setName] = useState('')
  const queryClient = useQueryClient()
  const checkedPath = useDebounced(path.trim(), 400)
  const detected = useQuery({
    queryKey: ['detect', checkedPath],
    queryFn: () => api.detect(checkedPath),
    enabled: checkedPath.length > 2,
  })
  const create = useMutation({
    mutationFn: () => api.createProject(path.trim(), name.trim()),
    onSuccess: (project) => {
      queryClient.invalidateQueries({ queryKey: ['projects'] })
      window.location.hash = `#/p/${encodeURIComponent(project.id)}`
    },
  })
  const browse = useMutation({
    mutationFn: () => api.pickFolder(path.trim()),
    onSuccess: (r) => { if (r.path) setPath(r.path) },
  })
  const info = detected.data
  // Only trust a check that is for exactly what is in the box now.
  const ready = !!info && info.problems.length === 0 && !detected.isFetching && path.trim() === checkedPath

  return (
    <form className="card new-project" onSubmit={(e) => { e.preventDefault(); if (ready) create.mutate() }}>
      <h2>New project</h2>
      <label>
        Game folder
        <span className="path-row">
          <input
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="C:\Games\MyGame"
            spellCheck={false}
            autoComplete="off"
          />
          <button type="button" onClick={() => browse.mutate()} disabled={browse.isPending}>
            {browse.isPending ? 'Choose in the window that opened…' : 'Browse…'}
          </button>
        </span>
        <small>The folder that holds the game's .exe and its “game” folder. The game's own files are never edited.</small>
      </label>
      {info && checkedPath && (info.problems.length > 0
        ? <ul className="problems">{info.problems.map((p) => <li key={p}>{p}</li>)}</ul>
        : (
          <dl className="facts">
            <dt>Ren'Py</dt><dd>{info.renpy_version ?? 'unknown version'}</dd>
            <dt>Launcher</dt><dd>{info.launcher}</dd>
            <dt>Python</dt><dd>{info.python}</dd>
          </dl>
        ))}
      <label>
        Project name
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder={info?.name ?? ''} />
      </label>
      <div className="actions">
        <button type="submit" className="primary" disabled={!ready || create.isPending}>
          {create.isPending ? 'Creating…' : 'Create and extract lines'}
        </button>
        <small>Extraction runs the game's own Ren'Py and takes about a minute.</small>
      </div>
      {browse.isError && <ErrorNote error={browse.error} />}
      {create.isError && <ErrorNote error={create.error} />}
    </form>
  )
}

function ProjectCard({ project }: { project: Project }) {
  const job = project.extract_job
  const total = speakable(project.counts)
  return (
    <a className="card project-card" href={`#/p/${encodeURIComponent(project.id)}`}>
      <h3>{project.name}</h3>
      <p className="path">{project.game_path}</p>
      {job?.status === 'running' ? <JobProgress job={job} /> : (
        <>
          <ProgressBar counts={project.counts} />
          <p className="muted">
            {(project.counts.total ?? 0).toLocaleString()} lines, {total.toLocaleString()} to voice
            {project.counts.stale ? `, ${project.counts.stale.toLocaleString()} out of date` : ''}
            {' · '}Ren'Py {project.renpy_version ?? '?'} · extracted {formatDate(project.extracted_at)}
          </p>
          {job?.status === 'failed' && <p className="error">The last extraction failed. Open the project for details.</p>}
        </>
      )}
    </a>
  )
}

export default function ProjectsPage() {
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: api.projects,
    refetchInterval: (q) => q.state.data?.projects.some((p) => p.extract_job?.status === 'running') ? 2000 : false,
  })
  return (
    <main className="page">
      <header className="page-head">
        <h1>Ren'Py Voice Creator</h1>
      </header>
      {projects.isError && (
        <p className="error">The backend isn't reachable ({projects.error.message}). Start it with “uv run voicecreator”.</p>
      )}
      <Readiness />
      <section className="project-list">
        {projects.data?.projects.map((p) => <ProjectCard key={p.id} project={p} />)}
        {projects.data?.projects.length === 0 && (
          <p className="muted">No projects yet. Point the form at a Ren'Py game to start one.</p>
        )}
      </section>
      <NewProject />
      {projects.data && <p className="muted small">Projects are kept in {projects.data.root}</p>}
    </main>
  )
}
