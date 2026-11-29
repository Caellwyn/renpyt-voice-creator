import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, voiced } from '../api'
import type { Orphan, Project } from '../api'
import { useProjectMutation } from '../hooks'
import { ErrorNote } from './bits'

/** After a game update: audio whose line has gone, and where it might belong now. */
export function OrphansPanel({ projectId }: { projectId: string }) {
  const [open, setOpen] = useState(false)
  const orphans = useQuery({ queryKey: ['p', projectId, 'orphans'], queryFn: () => api.orphans(projectId) })
  const carry = useProjectMutation(projectId, (o: Orphan) => api.carryOver(projectId, o.line_id, o.match!.line_id))
  const archive = useProjectMutation(projectId, (ids: number[]) => api.archiveOrphans(projectId, ids))
  const list = orphans.data?.orphans ?? []
  if (list.length === 0) return null
  const matched = list.filter((o) => o.match)
  const busy = carry.isPending || archive.isPending
  if (!open) {
    return (
      <div className="banner warn-banner">
        A game update removed {list.length.toLocaleString()} lines that have audio.{' '}
        {matched.length > 0 && <>{matched.length.toLocaleString()} look like they were reworded. </>}
        <button onClick={() => setOpen(true)}>Sort them out…</button>
      </div>
    )
  }
  return (
    <div className="banner orphans">
      <strong>Audio left behind by a game update</strong>
      <p className="muted small">
        Editing a line gives it a new ID, so its audio stays with the old one. Carry audio over to the reworded line,
        where it will show as out of date until you redo it, or archive it. Archived clips are moved to the project’s
        archive folder, not deleted.
      </p>
      <table className="label-table">
        <thead><tr><th>Removed line</th><th>Looks like it became</th><th /></tr></thead>
        <tbody>
          {list.map((o) => (
            <tr key={o.line_id}>
              <td>{o.text}<br /><span className="muted small">{o.file.replace(/^game\//, '')} · {o.label}</span></td>
              <td>
                {o.match
                  ? <>{o.match.text}<br /><span className="muted small">line {o.match.line_no} · {Math.round(o.match.similarity * 100)}% alike</span></>
                  : <span className="muted">Nothing similar in that scene</span>}
              </td>
              <td className="actions">
                {o.match && <button onClick={() => carry.mutate(o)} disabled={busy}>Carry over</button>}
                <button className="link" onClick={() => archive.mutate([o.line_id])} disabled={busy}>Archive</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="actions">
        <button onClick={() => archive.mutate(list.filter((o) => !o.match).map((o) => o.line_id))}
          disabled={busy || matched.length === list.length}>
          Archive all with no match
        </button>
        <button onClick={() => setOpen(false)}>Close</button>
      </div>
      {(carry.isError || archive.isError) && <ErrorNote error={carry.error ?? archive.error} />}
    </div>
  )
}

/** Pronunciations and skip rules. */
export function TextRules({ projectId }: { projectId: string }) {
  const [say, setSay] = useState({ pattern: '', replacement: '' })
  const [skip, setSkip] = useState('')
  const rules = useQuery({ queryKey: ['p', projectId, 'text-rules'], queryFn: () => api.textRules(projectId) })
  const add = useProjectMutation(projectId, (r: { kind: 'say' | 'skip'; pattern: string; replacement?: string }) =>
    api.addTextRule(projectId, r))
  const remove = useProjectMutation(projectId, (id: number) => api.deleteTextRule(projectId, id))
  const list = rules.data?.rules ?? []
  const changed = add.data?.lines_changed ?? remove.data?.lines_changed
  return (
    <section className="card settings">
      <h2>Words and lines</h2>
      <h3>Pronunciations</h3>
      <p className="muted small">
        When a word is said wrong, give the engine a spelling that sounds right. The game’s text isn’t changed.
        Clips already made from lines with that word will show as out of date.
      </p>
      <ul className="rule-list">
        {list.filter((r) => r.kind === 'say').map((r) => (
          <li key={r.id}>
            <strong>{r.pattern}</strong> is said as <strong>{r.replacement}</strong>
            <button className="link" onClick={() => remove.mutate(r.id)} disabled={remove.isPending}>Remove</button>
          </li>
        ))}
      </ul>
      <form className="row" onSubmit={(e) => {
        e.preventDefault()
        add.mutate({ kind: 'say', ...say }, { onSuccess: () => setSay({ pattern: '', replacement: '' }) })
      }}>
        <input placeholder="Word in the script" value={say.pattern} aria-label="Word in the script"
          onChange={(e) => setSay({ ...say, pattern: e.target.value })} />
        <input placeholder="Say it as" value={say.replacement} aria-label="Say it as"
          onChange={(e) => setSay({ ...say, replacement: e.target.value })} />
        <button type="submit" disabled={!say.pattern.trim() || !say.replacement.trim() || add.isPending}>Add</button>
      </form>

      <h3>Lines to skip</h3>
      <p className="muted small">
        Lines with no letters, hex strings and stray word fragments are skipped already. Add a pattern to skip more:
        a line is skipped when its whole text matches (a regular expression, ignoring case). For example <code>\*.*\*</code> skips
        lines that are only a sound effect in asterisks.
      </p>
      <ul className="rule-list">
        {list.filter((r) => r.kind === 'skip').map((r) => (
          <li key={r.id}>
            <code>{r.pattern}</code>
            <button className="link" onClick={() => remove.mutate(r.id)} disabled={remove.isPending}>Remove</button>
          </li>
        ))}
      </ul>
      <form className="row" onSubmit={(e) => {
        e.preventDefault()
        add.mutate({ kind: 'skip', pattern: skip }, { onSuccess: () => setSkip('') })
      }}>
        <input placeholder="Pattern" value={skip} spellCheck={false} aria-label="Skip pattern"
          onChange={(e) => setSkip(e.target.value)} />
        <button type="submit" disabled={!skip.trim() || add.isPending}>Add</button>
      </form>
      {changed !== undefined && <p className="muted small">{changed.toLocaleString()} lines changed.</p>}
      {(add.isError || remove.isError) && <ErrorNote error={add.error ?? remove.error} />}
    </section>
  )
}

/** What `voicecreator setup` would find. */
export function SetupCheck() {
  const check = useQuery({ queryKey: ['setup-check'], queryFn: api.setupCheck })
  if (!check.data) return null
  const missing = check.data.report.filter((l) => l.startsWith('MISSING'))
  return (
    <section className="card settings">
      <h2>Setup check</h2>
      {missing.length === 0
        ? <p className="good">Everything is in place.</p>
        : <p>Some things are missing. Run <code>uv run voicecreator setup</code> in the backend folder to build them.</p>}
      <ul className="check-list">
        {check.data.report.map((l) => {
          const ok = l.startsWith('OK')
          const optional = l.startsWith('OPTIONAL')
          return (
            <li key={l} className={ok ? 'good' : optional ? 'muted' : 'error'}>
              {ok ? '✓' : optional ? '–' : '✗'} {l.replace(/^(OK|MISSING|OPTIONAL)\s+/, '')}
            </li>
          )
        })}
      </ul>
      <button onClick={() => check.refetch()} disabled={check.isFetching}>Check again</button>
    </section>
  )
}

/** Remove a project and its folder for good. The game is never touched. */
export function DeleteProject({ project }: { project: Project }) {
  const queryClient = useQueryClient()
  const remove = useMutation({
    mutationFn: () => api.deleteProject(project.id),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: ['project', project.id] })
      queryClient.removeQueries({ queryKey: ['p', project.id] })
      queryClient.invalidateQueries({ queryKey: ['projects'] })
      window.location.hash = '#/'
    },
  })
  const clips = voiced(project.counts)
  const ask = () => {
    const what = clips > 0
      ? `Its ${clips.toLocaleString()} voiced lines, reference clips and voice packs are removed for good.`
      : 'Its folder is removed for good.'
    if (window.confirm(`Delete the project “${project.name}”? ${what} The game itself is not touched.`)) remove.mutate()
  }
  return (
    <>
      <button className="danger" onClick={ask} disabled={remove.isPending}>
        {remove.isPending ? 'Deleting…' : 'Delete this project'}
      </button>
      {remove.isError && <ErrorNote error={remove.error} />}
    </>
  )
}
