import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { LineDetail } from '../api'
import { useProjectMutation } from '../hooks'
import { ErrorNote } from './bits'

/** One thing the director is told, saved when you say so. */
function BriefField({ title, hint, value, rows, saving, onSave }: {
  title: string; hint: string; value: string; rows: number; saving: boolean; onSave: (text: string) => void
}) {
  const [draft, setDraft] = useState(value)
  const dirty = draft.trim() !== value.trim()
  return (
    <label className="brief-field">
      <strong>{title}</strong>
      <textarea rows={rows} value={draft} onChange={(e) => setDraft(e.target.value)} />
      <span className="muted small">{hint}</span>
      {dirty && (
        <span className="actions">
          <button type="button" className="primary" disabled={saving} onClick={() => onSave(draft)}>Save</button>
          <button type="button" onClick={() => setDraft(value)}>Discard</button>
        </span>
      )}
    </label>
  )
}

/** What the director model is told before it directs: about the whole story,
 *  where this scene sits in it, and the notes on the scene. The model sees
 *  only one scene at a time, so anything it should know from outside the
 *  scene has to be written here. */
export function DirectorBrief({ projectId, label, open, onOpen }: {
  projectId: string; label?: string; open: boolean; onOpen: (open: boolean) => void
}) {
  const project = useQuery({ queryKey: ['project', projectId], queryFn: () => api.project(projectId) })
  const scene = useQuery({
    queryKey: ['p', projectId, 'scene', label], queryFn: () => api.scene(projectId, label!), enabled: !!label,
  })
  const saveStory = useProjectMutation(projectId, (text: string) => api.updateProject(projectId, { story_brief: text }))
  const saveScene = useProjectMutation(projectId, (c: { notes?: string; context?: string }) =>
    api.saveScene(projectId, label!, c))
  const p = project.data
  const s = label ? scene.data : undefined
  if (!p || (label && !s)) return null
  const mine = s?.notes_source === 'edited by hand'
  const told = [
    p.story_brief ? 'the story' : null,
    s?.context ? 'where this scene sits' : null,
    s?.notes ? (mine ? 'your notes on the scene' : 'its own notes on the scene') : null,
  ].filter(Boolean)
  return (
    <details className="scene-notes" open={open}
      onToggle={(e) => { if (e.currentTarget.open !== open) onOpen(e.currentTarget.open) }}>
      <summary>
        What the director is told
        <span className="muted small"> · {told.length ? told.join(', ') : 'nothing beyond the scene itself yet'}</span>
      </summary>
      <div className="brief">
        <BriefField key={`story/${p.story_brief ?? ''}`} title="About the story" rows={4} value={p.story_brief ?? ''}
          saving={saveStory.isPending} onSave={(t) => saveStory.mutate(t)}
          hint="Given with every scene in this game: the premise, the tone, and who the main characters are to each other." />
        {label && s && (
          <>
            <BriefField key={`context/${s.context ?? ''}`} title={`Where “${label}” sits in the story`} rows={4}
              value={s.context ?? ''} saving={saveScene.isPending} onSave={(t) => saveScene.mutate({ context: t })}
              hint="What has happened before this scene, and what each character knows and wants coming into it. The model sees only this scene and the last few lines before it." />
            <BriefField key={`notes/${s.notes ?? ''}`} title="Notes on the scene" rows={6}
              value={s.notes ?? ''} saving={saveScene.isPending} onSave={(t) => saveScene.mutate({ notes: t })}
              hint={mine
                ? 'Yours. The model directs every line from these and does not write its own. Clear them to hand that back to the model.'
                : s.notes
                  ? `Written by ${s.notes_source}. Edit them to make them yours; they are then kept as they are.`
                  : 'Leave this empty and the model reads the scene and writes its own. Write them yourself to decide how the scene is played: the arc, what each character feels and hides, where the mood turns.'} />
          </>
        )}
        {!label && <p className="muted small">Choose a scene on the left to say where it sits or to write its notes.</p>}
        <p className="muted small">
          Who each character is comes from each voice’s “Who the character is”, on the Cast tab.
          Changing any of this doesn’t redo directions already written; direct the scene again with “redo” for that.
        </p>
        {(saveStory.isError || saveScene.isError) && <ErrorNote error={saveStory.error ?? saveScene.error} />}
      </div>
    </details>
  )
}

/** A line's direction, with a form to write it by hand. */
export function DirectionEditor({ projectId, d }: { projectId: string; d: LineDetail }) {
  const current = d.annotations.find((a) => a.is_current)
  const [draft, setDraft] = useState<{ emotion: string; pace: string; direction: string } | null>(null)
  const save = useProjectMutation(projectId, (v: { emotion: string; pace: string; direction: string }) =>
    api.saveAnnotation(projectId, d.id, v))
  if (draft === null) {
    return (
      <>
        {d.annotations.length === 0 && <p className="muted">Not directed yet.</p>}
        {d.annotations.map((a) => (
          <div key={a.id} className={a.is_current ? 'annotation' : 'annotation old'}>
            <p>
              {a.direction?.trim()
                || <em className="muted">No direction{a.source === 'edited by hand' ? ' (your choice: the director leaves it alone)' : ''}</em>}
            </p>
            <p className="muted small">
              {[a.emotion, a.pace && `${a.pace} pace`].filter(Boolean).join(' · ')}
              {' · '}{a.is_current ? 'current' : 'earlier'}, {a.source}
            </p>
          </div>
        ))}
        {!d.skip_reason && (
          <button className="link" data-guide="direction" onClick={() => setDraft({
            emotion: current?.emotion ?? '', pace: current?.pace ?? 'normal', direction: current?.direction ?? '',
          })}>
            {current ? 'Edit the direction' : 'Write a direction'}
          </button>
        )}
      </>
    )
  }
  return (
    <form className="spoken" onSubmit={(e) => { e.preventDefault(); save.mutate(draft, { onSuccess: () => setDraft(null) }) }}>
      <label className="small">
        Direction: one sentence an actor could act on
        <textarea rows={3} value={draft.direction} onChange={(e) => setDraft({ ...draft, direction: e.target.value })} />
      </label>
      <div className="row">
        <label className="small">Emotion
          <input value={draft.emotion} onChange={(e) => setDraft({ ...draft, emotion: e.target.value })} />
        </label>
        <label className="small">Pace
          <select value={draft.pace} onChange={(e) => setDraft({ ...draft, pace: e.target.value })}>
            <option value="slow">slow</option><option value="normal">normal</option><option value="fast">fast</option>
          </select>
        </label>
      </div>
      <div className="actions">
        <button type="submit" disabled={save.isPending}>Save</button>
        <button type="button" onClick={() => setDraft(null)}>Cancel</button>
      </div>
      {save.isError && <ErrorNote error={save.error} />}
    </form>
  )
}
