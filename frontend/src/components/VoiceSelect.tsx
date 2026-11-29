import { useState } from 'react'
import { api } from '../api'
import type { Voice } from '../api'
import { useProjectMutation } from '../hooks'
import { ErrorNote } from './bits'

/** Options for a voice picker: the character's own voices (their roster)
 *  first, then every other voice under "Other voices". Without a roster, all
 *  voices in one list. `suffix` follows each name. */
export function VoiceOptions({ voices, roster, suffix = '' }: { voices: Voice[]; roster?: number[]; suffix?: string }) {
  const own = roster ? voices.filter((v) => roster.includes(v.id)) : []
  const others = roster ? voices.filter((v) => !roster.includes(v.id)) : voices
  const options = (list: Voice[]) => list.map((v) => <option key={v.id} value={v.id}>{v.name}{suffix}</option>)
  return (
    <>
      {options(own)}
      {own.length > 0 && others.length > 0
        ? <optgroup label="Other voices">{options(others)}</optgroup>
        : options(others)}
    </>
  )
}

/** A voice picker whose value is a voice ID, '' for the unset choice, or
 *  'nobody' to leave the lines silent. */
export default function VoiceSelect({ voices, roster, value, onChange, unset, disabled, label }: {
  voices: Voice[]; roster?: number[]; value: string; onChange: (v: string) => void
  unset: string; disabled?: boolean; label?: string
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled} aria-label={label}>
      <option value="">{unset}</option>
      <VoiceOptions voices={voices} roster={roster} />
      <option value="nobody">Nobody (leave silent)</option>
    </select>
  )
}

export type MadeVoice = { id: number; name: string; assigned: boolean }

/** Name and make a new voice for a character, from wherever their lines are
 *  being chosen. Their first voice becomes their voice everywhere. */
export function NewVoiceInline({ projectId, who, title, onMade, onCancel }: {
  projectId: string; who: string; title: string; onMade: (voice: MadeVoice) => void; onCancel: () => void
}) {
  const [name, setName] = useState('')
  const make = useProjectMutation(projectId, () => api.addToRoster(projectId, { who, name }))
  return (
    <form className="new-voice" onSubmit={(e) => {
      e.preventDefault()
      if (name.trim()) make.mutate(undefined, { onSuccess: onMade })
    }}>
      <input value={name} onChange={(e) => setName(e.target.value)} placeholder={`Name of ${title}’s new voice`}
        aria-label="Name of the new voice" autoFocus />
      <button type="submit" disabled={!name.trim() || make.isPending}>{make.isPending ? 'Making…' : 'Make it'}</button>
      <button type="button" className="link" onClick={onCancel}>Cancel</button>
      {make.isError && <ErrorNote error={make.error} />}
    </form>
  )
}
