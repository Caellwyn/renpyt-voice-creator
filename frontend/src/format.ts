import type { Speaker } from './api'

export function formatDate(iso: string | null): string {
  if (!iso) return 'never'
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

/** What to call a line's speaker. Unlabelled lines are narration, or a thought
 *  when a voice rule says they are someone's inner monologue. */
export function speakerName(line: { who: string; thought: boolean }, speakers: Record<string, Speaker>): string {
  if (line.who === '') return line.thought ? 'thought' : 'narration'
  return speakers[line.who]?.display_name ?? line.who
}
