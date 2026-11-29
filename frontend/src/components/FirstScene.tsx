import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { Project, SceneSuggestion } from '../api'
import { remember, useProjectMutation } from '../hooks'
import { ErrorNote } from './bits'

/** After extracting a new game: a first scene to voice from start to finish
 *  before the rest. Where the game begins, when play's order is known, and a
 *  few easy scenes: few characters, not many lines. */
export default function FirstScene({ project }: { project: Project }) {
  const id = project.id
  const suggestions = useQuery({ queryKey: ['p', id, 'scene-suggestions'], queryFn: () => api.sceneSuggestions(id) })
  const choose = useProjectMutation(id, (label: string) => api.updateProject(id, { first_scene: label }))
  const pick = (sc: SceneSuggestion) => choose.mutate(sc.label, {
    onSuccess: () => {
      // The Cast tab opens on that scene's characters; the Script tab, on the scene.
      remember(`cast:${id}:scene`, sc.label)
      remember(`cast:${id}:unused`, null)
      remember(`script:${id}:scope`, { file: sc.file, label: sc.label })
      remember(`script:${id}:open`, [sc.file])
      window.location.hash = `#/p/${encodeURIComponent(id)}/cast`
    },
  })
  const later = () => choose.mutate('')
  const d = suggestions.data
  if (!d) return null
  const scene = (sc: SceneSuggestion, why: string) => (
    <li key={sc.label} className="first-scene">
      <div>
        <strong>{sc.label}</strong> <span className="muted small">{why}</span>
        <p className="small">
          {sc.lines.toLocaleString()} lines · {sc.speakers.join(', ')}
          {sc.first_line && <span className="muted"> · “{sc.first_line}”</span>}
        </p>
      </div>
      <button className="primary" onClick={() => pick(sc)} disabled={choose.isPending}>Start here</button>
    </li>
  )
  return (
    <section className="card first-scenes">
      <h2>Choose a first scene</h2>
      <p>
        Voice one scene from start to finish before the rest: give its characters voices, voice it, listen, and hear
        it in the game. You'll learn what your voices sound like on real lines while changing them is still cheap.
      </p>
      <ul>
        {d.beginning && scene(d.beginning, 'where the game begins')}
        {d.easy.map((sc) => scene(sc, `${sc.speaker_count} ${sc.speaker_count === 1 ? 'voice' : 'voices'} to make`))}
      </ul>
      {!d.story_known && (
        <p className="muted small">The order of play couldn't be followed in this game, so these are in file order.</p>
      )}
      <div className="actions">
        <a className="button" href={`#/p/${encodeURIComponent(id)}`} onClick={later}>I'll pick one in the script</a>
        <button className="link" onClick={later} disabled={choose.isPending}>Not now</button>
      </div>
      {choose.isError && <ErrorNote error={choose.error} />}
    </section>
  )
}
