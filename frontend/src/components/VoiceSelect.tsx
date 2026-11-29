import type { Voice } from '../api'

/** Options for a voice picker: the character's own voices (their roster)
 *  first, then every other voice under "Other voices". Without a roster, all
 *  voices in one list. */
export function VoiceOptions({ voices, roster }: { voices: Voice[]; roster?: number[] }) {
  const own = roster ? voices.filter((v) => roster.includes(v.id)) : []
  const others = roster ? voices.filter((v) => !roster.includes(v.id)) : voices
  const options = (list: Voice[]) => list.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)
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
