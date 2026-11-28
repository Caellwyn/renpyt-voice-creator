import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { RuleInput, Speaker, Voice, VoiceRule } from '../api'
import { remember, useProjectMutation, useStored } from '../hooks'
import { ErrorNote } from './bits'

const MAX_LABELS = 200

function speakerTitle(s: Speaker): string {
  return s.who === '' ? 'Narration (no speaker)' : s.display_name ?? s.who
}

/** What a name sorts by: its letters, without text tags or leading punctuation.
 *  Names with no letters at all ("???") go after the ones that have some. */
function sortName(s: Speaker): string {
  const plain = speakerTitle(s).replace(/\{[^}]*\}/g, '').replace(/^[^\p{L}\p{N}]+/u, '')
  return plain ? plain : `\uffff${speakerTitle(s)}`
}

/** A voice picker whose value is a voice ID, '' for "not set" or 'nobody'. */
function VoiceSelect({ voices, value, onChange, unset, disabled }: {
  voices: Voice[]; value: string; onChange: (v: string) => void; unset: string; disabled?: boolean
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
      <option value="">{unset}</option>
      {voices.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
      <option value="nobody">Nobody (leave silent)</option>
    </select>
  )
}

function ruleValue(rule: VoiceRule | undefined): string {
  if (!rule) return ''
  return rule.voice_id === null ? 'nobody' : String(rule.voice_id)
}

function describeRule(r: VoiceRule): string {
  if (r.scope === 'global') return 'Everywhere'
  if (r.scope === 'file') return `In ${r.file}`
  if (r.scope === 'label') return `In label ${r.label}`
  return `${r.file}, lines ${r.first_line}–${r.last_line}`
}

function RangeRuleForm({ projectId, who, voices, files }: { projectId: string; who: string; voices: Voice[]; files: string[] }) {
  const [file, setFile] = useState('')
  const [first, setFirst] = useState('')
  const [last, setLast] = useState('')
  const [voice, setVoice] = useState('')
  const rule: RuleInput | null = file && first && last && voice ? {
    who, scope: 'lines', file, first_line: Number(first), last_line: Number(last),
    voice_id: voice === 'nobody' ? null : Number(voice),
  } : null
  const preview = useQuery({
    queryKey: ['p', projectId, 'rule-preview', rule],
    queryFn: () => api.previewRule(projectId, rule!),
    enabled: !!rule && Number(first) <= Number(last),
  })
  const save = useProjectMutation(projectId, (r: RuleInput) => api.saveRule(projectId, r))
  return (
    <form className="range-rule" onSubmit={(e) => { e.preventDefault(); if (rule) save.mutate(rule, { onSuccess: () => { setFirst(''); setLast('') } }) }}>
      <strong>Add a rule for a range of lines</strong>
      <div className="row">
        <select value={file} onChange={(e) => setFile(e.target.value)} aria-label="File">
          <option value="">File…</option>
          {files.map((f) => <option key={f} value={f}>{f.replace(/^game\//, '')}</option>)}
        </select>
        <input type="number" min={1} placeholder="first line" value={first} onChange={(e) => setFirst(e.target.value)} />
        <input type="number" min={1} placeholder="last line" value={last} onChange={(e) => setLast(e.target.value)} />
        <VoiceSelect voices={voices} value={voice} onChange={setVoice} unset="Voice…" />
        <button type="submit" disabled={!rule || save.isPending}>Add</button>
      </div>
      {preview.data && (
        <p className="muted small">
          Covers {preview.data.matching.toLocaleString()} speakable lines
          {preview.data.sample[0] && <>, starting with “{preview.data.sample[0].text}”</>}.
        </p>
      )}
      {(preview.isError || save.isError) && <ErrorNote error={preview.error ?? save.error} />}
    </form>
  )
}

/** Point the Script tab at one scene, showing all of it. The Cast tab keeps
 *  its own place, so coming back lands on the same character. */
function showInScript(projectId: string, file: string, label: string) {
  const at = `script:${projectId}`
  remember(`${at}:scope`, { file, label })
  remember(`${at}:open`, [file])
  remember(`${at}:statuses`, [])
  remember(`${at}:who`, '*')
  remember(`${at}:voice`, '')
  remember(`${at}:search`, '')
  remember(`${at}:selected`, null)
}

function SpeakerPanel({ projectId, speaker, voices, rules, files }: {
  projectId: string; speaker: Speaker; voices: Voice[]; rules: VoiceRule[]; files: string[]
}) {
  const who = speaker.who
  const [find, setFind] = useState('')
  const labels = useQuery({
    queryKey: ['p', projectId, 'speaker-labels', who],
    queryFn: () => api.speakerLabels(projectId, who),
  })
  const save = useProjectMutation(projectId, (r: RuleInput) => api.saveRule(projectId, r))
  const remove = useProjectMutation(projectId, (id: number) => api.deleteRule(projectId, id))
  const quick = useProjectMutation(projectId, async (name: string) => {
    const voice = await api.createVoice(projectId, { name })
    return api.saveRule(projectId, { who, scope: 'global', voice_id: voice.id })
  })

  const mine = rules.filter((r) => r.who === who)
  const globalRule = mine.find((r) => r.scope === 'global')
  const labelRules = new Map(mine.filter((r) => r.scope === 'label').map((r) => [r.label, r]))
  const voiceName = (id: string) => id === 'none' ? 'no voice' : voices.find((v) => String(v.id) === id)?.name ?? '?'
  const busy = save.isPending || remove.isPending || quick.isPending

  // Choosing "not set" removes the rule; anything else creates or replaces it.
  const setRule = (existing: VoiceRule | undefined, base: RuleInput, value: string) => {
    if (value === '') { if (existing) remove.mutate(existing.id) } else {
      save.mutate({ ...base, thought: existing?.thought ?? false, voice_id: value === 'nobody' ? null : Number(value) })
    }
  }

  const needle = find.trim().toLowerCase()
  const shown = (labels.data?.labels ?? []).filter((l) => !needle || l.label.toLowerCase().includes(needle))
  const suggested = (speaker.display_name ?? '').replace(/[^A-Za-z0-9 ]/g, '').trim()

  return (
    <section className="cast-detail">
      <h2>{speakerTitle(speaker)} {who && <span className="muted">({who})</span>}</h2>
      <p className="muted">
        {speaker.speakable.toLocaleString()} lines to voice, {speaker.unassigned.toLocaleString()} with no voice yet.
      </p>

      <div className="assign">
        <label>
          Voice for these lines everywhere
          <VoiceSelect voices={voices} value={ruleValue(globalRule)} unset="Not set" disabled={busy}
            onChange={(v) => setRule(globalRule, { who, scope: 'global', voice_id: null }, v)} />
        </label>
        {who === '' && globalRule && (
          <label className="check">
            <input type="checkbox" checked={globalRule.thought} disabled={busy}
              onChange={(e) => save.mutate({ who, scope: 'global', voice_id: globalRule.voice_id, thought: e.target.checked })} />
            These are that character's inner thoughts
          </label>
        )}
        {!globalRule && suggested && !voices.some((v) => v.name === suggested.toLowerCase().replace(/ +/g, '_')) && (
          <button onClick={() => quick.mutate(suggested)} disabled={busy}>
            Create a voice called “{suggested}” for them
          </button>
        )}
      </div>
      {(save.isError || remove.isError || quick.isError) && <ErrorNote error={save.error ?? remove.error ?? quick.error} />}

      {mine.filter((r) => r.scope !== 'global' && r.scope !== 'label').length > 0 && (
        <>
          <h3>Other rules</h3>
          <ul className="rule-list">
            {mine.filter((r) => r.scope !== 'global' && r.scope !== 'label').map((r) => (
              <li key={r.id}>
                {describeRule(r)} → <strong>{r.voice_id === null ? 'nobody' : voiceName(String(r.voice_id))}</strong>
                <span className="muted"> · {(r.matching ?? 0).toLocaleString()} lines{r.note ? ` · ${r.note}` : ''}</span>
                <button className="link" onClick={() => remove.mutate(r.id)} disabled={busy}>Remove</button>
              </li>
            ))}
          </ul>
        </>
      )}
      <RangeRuleForm projectId={projectId} who={who} voices={voices} files={files} />

      <h3>By label</h3>
      <p className="muted small">
        A label is a scene. Set a voice here when this speaker is someone different in one scene,
        such as a narrator in the opening or “???” before a character is named.
        Click a label to read that scene on the Script tab; the Cast tab brings you back here.
      </p>
      <input type="search" placeholder="Find a label" value={find} onChange={(e) => setFind(e.target.value)} />
      <table className="label-table">
        <thead><tr><th>Label</th><th>Lines</th><th>Now voiced by</th><th>Voice in this label</th></tr></thead>
        <tbody>
          {shown.slice(0, MAX_LABELS).map((l) => (
            <tr key={l.label}>
              <td>
                <a href={`#/p/${encodeURIComponent(projectId)}/script`} title={`Read this scene in the script (${l.file})`}
                  onClick={() => showInScript(projectId, l.file, l.label)}>
                  {l.label}
                </a>
              </td>
              <td className="num">{l.lines}</td>
              <td>{Object.entries(l.voices).map(([id, n]) => `${voiceName(id)}${Object.keys(l.voices).length > 1 ? ` (${n})` : ''}`).join(', ')}</td>
              <td>
                <VoiceSelect voices={voices} value={ruleValue(labelRules.get(l.label))} unset="Same as everywhere" disabled={busy}
                  onChange={(v) => setRule(labelRules.get(l.label), { who, scope: 'label', label: l.label, voice_id: null }, v)} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {shown.length > MAX_LABELS && (
        <p className="muted small">Showing the first {MAX_LABELS} of {shown.length.toLocaleString()} labels. Use the search to narrow them.</p>
      )}
    </section>
  )
}

export default function CastView({ projectId }: { projectId: string }) {
  const [selected, setSelected] = useStored<string | null>(`cast:${projectId}:selected`, null)
  const [find, setFind] = useState('')
  const [onlyUnassigned, setOnlyUnassigned] = useState(false)
  const speakers = useQuery({ queryKey: ['p', projectId, 'speakers'], queryFn: () => api.speakers(projectId) })
  const voices = useQuery({ queryKey: ['p', projectId, 'voices'], queryFn: () => api.voices(projectId) })
  const rules = useQuery({ queryKey: ['p', projectId, 'rules'], queryFn: () => api.rules(projectId) })
  const tree = useQuery({ queryKey: ['p', projectId, 'tree'], queryFn: () => api.tree(projectId) })

  const voiceList = useMemo(() => voices.data?.voices ?? [], [voices.data])
  const files = useMemo(() => (tree.data?.files ?? []).map((f) => f.file), [tree.data])
  const needle = find.trim().toLowerCase()
  // Alphabetical, with narration first: it isn't a character and everyone needs it.
  const shown = (speakers.data?.speakers ?? []).filter((s) =>
    s.speakable > 0
    && (!onlyUnassigned || s.unassigned > 0)
    && (!needle || speakerTitle(s).toLowerCase().includes(needle) || s.who.toLowerCase().includes(needle)))
    .sort((a, b) => Number(b.who === '') - Number(a.who === '')
      || sortName(a).localeCompare(sortName(b), undefined, { sensitivity: 'base', numeric: true }))
  const current = speakers.data?.speakers.find((s) => s.who === selected)

  return (
    <div className="cast">
      <aside className="cast-list">
        <div className="cast-tools">
          <input type="search" placeholder="Find a character" value={find} onChange={(e) => setFind(e.target.value)} />
          <label className="check">
            <input type="checkbox" checked={onlyUnassigned} onChange={(e) => setOnlyUnassigned(e.target.checked)} />
            Only those with unvoiced lines
          </label>
        </div>
        <div className="cast-scroll">
          {shown.map((s) => {
            const names = Object.keys(s.voices).map((id) => voiceList.find((v) => String(v.id) === id)?.name ?? '?')
            return (
              <button key={s.who} className={`cast-row ${s.who === selected ? 'on' : ''}`} onClick={() => setSelected(s.who)}>
                <span className="swatch" style={{ background: s.who ? s.color ?? 'transparent' : 'transparent' }} />
                <span className="cast-name">{s.who === '' ? <em>{speakerTitle(s)}</em> : speakerTitle(s)}</span>
                <span className="muted small">{s.speakable.toLocaleString()}</span>
                <span className={`small ${names.length ? '' : 'muted'}`}>
                  {names.join(', ') || 'no voice'}
                  {names.length > 0 && s.unassigned > 0 && <span className="muted"> + {s.unassigned.toLocaleString()} unset</span>}
                </span>
              </button>
            )
          })}
          {speakers.data && shown.length === 0 && <p className="muted pad">No characters match.</p>}
        </div>
      </aside>
      {current
        ? <SpeakerPanel key={current.who} projectId={projectId} speaker={current} voices={voiceList}
            rules={rules.data?.rules ?? []} files={files} />
        : (
          <section className="cast-detail">
            <h2>Who voices what</h2>
            <p>
              Pick a character to give their lines a voice. Lines with no speaker are narration:
              they can go to a narrator, or to a character as inner thoughts, and differently in different scenes.
            </p>
            {voiceList.length === 0 && (
              <p className="muted">There are no voices yet. Picking a character offers to create one for them, or make them on the Voices tab.</p>
            )}
          </section>
        )}
    </div>
  )
}
