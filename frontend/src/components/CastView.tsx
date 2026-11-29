import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { RuleInput, Speaker, Voice, VoiceRule } from '../api'
import { remember, useProjectMutation, useStored } from '../hooks'
import { ErrorNote } from './bits'
import VoiceEditor from './VoiceEditor'
import VoiceSelect from './VoiceSelect'

const MAX_LABELS = 200

type Named = { who: string; display_name: string | null }

function speakerTitle(s: Named): string {
  return s.who === '' ? 'Narration (no speaker)' : s.display_name ?? s.who
}

/** What a name sorts by: its letters, without text tags or leading punctuation.
 *  Names with no letters at all ("???") go after the ones that have some. */
function sortName(s: Named): string {
  const plain = speakerTitle(s).replace(/\{[^}]*\}/g, '').replace(/^[^\p{L}\p{N}]+/u, '')
  return plain ? plain : `￿${speakerTitle(s)}`
}

/** A first voice's suggested name: the character's name without text tags, or
 *  their variable when the name has no letters ("???"). */
function suggestedName(s: Named): string {
  if (s.who === '') return 'narrator'
  const plain = (s.display_name ?? '').replace(/\{[^}]*\}/g, '').trim()
  return /[\p{L}\p{N}]/u.test(plain) ? plain : s.who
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

/** Where a character's rules use one of their voices, in a few words. */
function whereUsed(rules: VoiceRule[], who: string, voiceId: number): string {
  const mine = rules.filter((r) => r.who === who && r.voice_id === voiceId)
  const parts: string[] = []
  if (mine.some((r) => r.scope === 'global')) parts.push('everywhere')
  const scenes = mine.filter((r) => r.scope === 'label').length
  if (scenes) parts.push(`${scenes} ${scenes === 1 ? 'scene' : 'scenes'}`)
  const files = mine.filter((r) => r.scope === 'file').length
  if (files) parts.push(`${files} ${files === 1 ? 'file' : 'files'}`)
  const ranges = mine.filter((r) => r.scope === 'lines')
  const lines = ranges.reduce((n, r) => n + (r.matching ?? 0), 0)
  if (ranges.length) parts.push(`${lines.toLocaleString()} chosen ${lines === 1 ? 'line' : 'lines'}`)
  return parts.join(', ') || 'not used yet'
}

function RangeRuleForm({ projectId, who, voices, roster, files }: {
  projectId: string; who: string; voices: Voice[]; roster: number[]; files: string[]
}) {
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
        <VoiceSelect voices={voices} roster={roster} value={voice} onChange={setVoice} unset="Voice…" label="Voice" />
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
  remember(`${at}:picked`, [])     // a selection from another scene would act on lines out of sight
}

/** Make a new voice for a character. Their first one speaks all their lines. */
function NewVoice({ projectId, speaker, from, onMade }: {
  projectId: string; speaker: Speaker; from: Voice | undefined; onMade: (id: number) => void
}) {
  const [name, setName] = useState(from ? '' : suggestedName(speaker))
  const [copyBrief, setCopyBrief] = useState(true)
  const make = useProjectMutation(projectId, () => api.addToRoster(projectId, {
    who: speaker.who, name, copy_brief_from: from && copyBrief && from.annotator_brief ? from.id : undefined,
  }))
  return (
    <form className="new-voice" onSubmit={(e) => {
      e.preventDefault()
      if (name.trim()) make.mutate(undefined, { onSuccess: (v) => { setName(''); onMade(v.id) } })
    }}>
      <input value={name} onChange={(e) => setName(e.target.value)} aria-label="Name of the new voice"
        placeholder={from ? `For example, ${from.name}_whisper` : 'Name of the voice'} />
      <button type="submit" className={from ? undefined : 'primary'} disabled={!name.trim() || make.isPending} data-guide="new-voice">
        {make.isPending ? 'Making the voice…' : `New voice for ${speakerTitle(speaker)}`}
      </button>
      {from?.annotator_brief && (
        <label className="check small">
          <input type="checkbox" checked={copyBrief} onChange={(e) => setCopyBrief(e.target.checked)} />
          Start its “Who the character is” from {from.name}
        </label>
      )}
      {make.isError && <ErrorNote error={make.error} />}
    </form>
  )
}

/** Put a voice someone else uses on this character's roster too. */
function UseAnother({ projectId, who, voices, roster, onAdded }: {
  projectId: string; who: string; voices: Voice[]; roster: number[]; onAdded: (id: number) => void
}) {
  const [pick, setPick] = useState('')
  const add = useProjectMutation(projectId, (id: number) => api.addToRoster(projectId, { who, voice_id: id }))
  const others = voices.filter((v) => !roster.includes(v.id))
  if (others.length === 0) return null
  return (
    <span className="actions">
      <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="A voice from someone else">
        <option value="">Use a voice from someone else…</option>
        {others.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
      </select>
      <button disabled={!pick || add.isPending}
        onClick={() => add.mutate(Number(pick), { onSuccess: (r) => { setPick(''); onAdded(r.id) } })}>
        Add
      </button>
      {add.isError && <ErrorNote error={add.error} />}
    </span>
  )
}

function CharacterPanel({ projectId, speaker, here, scene, voices, rules, files, voiceSel, onVoice, nameOf }: {
  projectId: string; speaker: Speaker; here: Speaker | undefined; scene: string
  voices: Voice[]; rules: VoiceRule[]; files: string[]
  voiceSel: number | null; onVoice: (id: number) => void; nameOf: (who: string) => string
}) {
  const who = speaker.who
  const title = speakerTitle(speaker)
  const [find, setFind] = useState('')
  const labels = useQuery({
    queryKey: ['p', projectId, 'speaker-labels', who],
    queryFn: () => api.speakerLabels(projectId, who),
  })
  const save = useProjectMutation(projectId, (r: RuleInput) => api.saveRule(projectId, r))
  const remove = useProjectMutation(projectId, (id: number) => api.deleteRule(projectId, id))
  const takeOff = useProjectMutation(projectId, (id: number) => api.removeFromRoster(projectId, who, id))

  const mine = rules.filter((r) => r.who === who)
  const globalRule = mine.find((r) => r.scope === 'global')
  const labelRules = new Map(mine.filter((r) => r.scope === 'label').map((r) => [r.label, r]))
  const otherRules = mine.filter((r) => r.scope !== 'global' && r.scope !== 'label')
  const roster = speaker.roster
  const rosterVoices = roster.map((id) => voices.find((v) => v.id === id)).filter((v): v is Voice => !!v)
  const chosen = rosterVoices.find((v) => v.id === voiceSel)
    ?? rosterVoices.find((v) => v.id === globalRule?.voice_id) ?? rosterVoices[0]
  const voiceName = (id: string) => id === 'none' ? 'no voice' : voices.find((v) => String(v.id) === id)?.name ?? '?'
  const busy = save.isPending || remove.isPending

  // Choosing "not set" removes the rule; anything else creates or replaces it.
  const setRule = (existing: VoiceRule | undefined, base: RuleInput, value: string) => {
    if (value === '') { if (existing) remove.mutate(existing.id) } else {
      save.mutate({ ...base, thought: existing?.thought ?? false, voice_id: value === 'nobody' ? null : Number(value) })
    }
  }

  const needle = find.trim().toLowerCase()
  const shown = (labels.data?.labels ?? []).filter((l) => !needle || l.label.toLowerCase().includes(needle))
  const usedBy = chosen ? chosen.cast.filter((w) => w !== who).map(nameOf).join(', ') : ''

  return (
    <section className="cast-detail wide">
      <h2>{title} {who && <span className="muted">({who})</span>}</h2>
      <p className="muted">
        {here && scene ? `${here.speakable.toLocaleString()} lines to voice in ${scene}; ` : ''}
        {speaker.speakable.toLocaleString()} in the whole game, {speaker.unassigned.toLocaleString()} with no voice yet.
      </p>

      <h3>Who speaks their lines</h3>
      <div className="assign">
        <label>
          Everywhere
          <VoiceSelect voices={voices} roster={roster} value={ruleValue(globalRule)} unset="Not set" disabled={busy}
            onChange={(v) => setRule(globalRule, { who, scope: 'global', voice_id: null }, v)} />
        </label>
        {who === '' && globalRule && (
          <label className="check">
            <input type="checkbox" checked={globalRule.thought} disabled={busy}
              onChange={(e) => save.mutate({ who, scope: 'global', voice_id: globalRule.voice_id, thought: e.target.checked })} />
            These are that character's inner thoughts
          </label>
        )}
        {scene && here && (
          <label>
            In {scene}
            <VoiceSelect voices={voices} roster={roster} value={ruleValue(labelRules.get(scene))} unset="Same as everywhere"
              disabled={busy} onChange={(v) => setRule(labelRules.get(scene), { who, scope: 'label', label: scene, voice_id: null }, v)} />
          </label>
        )}
      </div>
      <p className="muted small">
        A narrower choice always wins: one line over a range of lines, a range over a scene, a scene over everywhere.
        Choose a voice for one line, or a stretch of lines, on the Script tab.
      </p>
      {(save.isError || remove.isError) && <ErrorNote error={save.error ?? remove.error} />}

      <details className="earlier">
        <summary>Scene by scene ({(labels.data?.labels.length ?? 0).toLocaleString()} scenes)</summary>
        <p className="muted small">
          Set a voice for one scene when this speaker is someone different there, such as a narrator in the opening
          or “???” before a character is named. Click a scene to read it on the Script tab.
        </p>
        <input type="search" placeholder="Find a scene" value={find} onChange={(e) => setFind(e.target.value)} />
        <table className="label-table">
          <thead><tr><th>Scene</th><th>Lines</th><th>Now voiced by</th><th>Voice in this scene</th></tr></thead>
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
                  <VoiceSelect voices={voices} roster={roster} value={ruleValue(labelRules.get(l.label))} unset="Same as everywhere"
                    disabled={busy} onChange={(v) => setRule(labelRules.get(l.label), { who, scope: 'label', label: l.label, voice_id: null }, v)} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length > MAX_LABELS && (
          <p className="muted small">Showing the first {MAX_LABELS} of {shown.length.toLocaleString()} scenes. Use the search to narrow them.</p>
        )}
      </details>
      <details className="earlier">
        <summary>Ranges of lines{otherRules.length ? ` (${otherRules.length.toLocaleString()} rules)` : ''}</summary>
        {otherRules.length > 0 && (
          <ul className="rule-list">
            {otherRules.map((r) => (
              <li key={r.id}>
                {describeRule(r)} → <strong>{r.voice_id === null ? 'nobody' : voiceName(String(r.voice_id))}</strong>
                <span className="muted"> · {(r.matching ?? 0).toLocaleString()} lines{r.note ? ` · ${r.note}` : ''}</span>
                <button className="link" onClick={() => remove.mutate(r.id)} disabled={busy}>Remove</button>
              </li>
            ))}
          </ul>
        )}
        <RangeRuleForm projectId={projectId} who={who} voices={voices} roster={roster} files={files} />
      </details>

      <h3>Voices</h3>
      {rosterVoices.length === 0 && (
        <p>
          {title} has no voice yet. Make one: it speaks all of their lines until you choose otherwise. A character
          who sounds different somewhere, hoarse in one scene or younger in a flashback, gets a second voice later.
        </p>
      )}
      {rosterVoices.length > 0 && (
        <div className="roster">
          {rosterVoices.map((v) => {
            const current = v.versions.find((x) => x.is_current)
            return (
              <button key={v.id} className={`roster-card ${v.id === chosen?.id ? 'on' : ''}`}
                onClick={() => { takeOff.reset(); onVoice(v.id) }}>
                <strong>{v.name}</strong>
                <span className={`chip ${current ? 'chip-voiced' : 'chip-stale'}`}>
                  {current ? `v${current.number}` : 'no reference clip yet'}
                </span>
                <span className="muted small">{whereUsed(rules, who, v.id)}</span>
              </button>
            )
          })}
        </div>
      )}
      <div className="actions">
        <NewVoice key={rosterVoices.length} projectId={projectId} speaker={speaker} from={chosen} onMade={onVoice} />
        <UseAnother projectId={projectId} who={who} voices={voices} roster={roster} onAdded={onVoice} />
      </div>

      {chosen && (
        <VoiceEditor key={chosen.id} projectId={projectId} voice={chosen} usedBy={usedBy} preferLabel={scene || undefined}
          actions={
            <>
              <button className="link" onClick={() => takeOff.mutate(chosen.id)} disabled={takeOff.isPending}
                title={`Stop offering this voice for ${title}. Their lines must not use it.`}>
                Remove from {title}
              </button>
              {takeOff.isError && <ErrorNote error={takeOff.error} />}
            </>
          } />
      )}
    </section>
  )
}

/** A voice no character has on their roster: from before rosters, or given up by everyone. */
function UnusedVoicePanel({ projectId, voice, speakers, onGiven }: {
  projectId: string; voice: Voice; speakers: Speaker[]; onGiven: (who: string) => void
}) {
  const [who, setWho] = useState<string | null>(null)
  const give = useProjectMutation(projectId, (w: string) => api.addToRoster(projectId, { who: w, voice_id: voice.id }))
  return (
    <section className="cast-detail wide">
      <p className="muted">
        No character has this voice yet. Give it to the one it's for, and it's offered first wherever you choose their
        voice. A character with no voice yet starts speaking with it everywhere.
      </p>
      <div className="actions">
        <select value={who ?? '*'} onChange={(e) => setWho(e.target.value === '*' ? null : e.target.value)}
          aria-label="Character to give the voice to">
          <option value="*">Give it to…</option>
          {speakers.map((s) => <option key={s.who} value={s.who}>{speakerTitle(s)}</option>)}
        </select>
        <button disabled={who === null || give.isPending}
          onClick={() => { if (who !== null) give.mutate(who, { onSuccess: () => onGiven(who) }) }}>
          Give
        </button>
      </div>
      {give.isError && <ErrorNote error={give.error} />}
      <VoiceEditor key={voice.id} projectId={projectId} voice={voice} />
    </section>
  )
}

export default function CastView({ projectId }: { projectId: string }) {
  const at = `cast:${projectId}`
  const [selected, setSelected] = useStored<string | null>(`${at}:selected`, null)
  const [voiceSel, setVoiceSel] = useStored<number | null>(`${at}:voice`, null)
  const [unused, setUnused] = useStored<number | null>(`${at}:unused`, null)
  const [scene, setScene] = useStored(`${at}:scene`, '')
  const [find, setFind] = useState('')
  const [onlyNeeding, setOnlyNeeding] = useState(false)
  const speakers = useQuery({ queryKey: ['p', projectId, 'speakers'], queryFn: () => api.speakers(projectId) })
  const inScene = useQuery({
    queryKey: ['p', projectId, 'speakers', scene],
    queryFn: () => api.speakers(projectId, scene),
    enabled: !!scene,
  })
  const voices = useQuery({ queryKey: ['p', projectId, 'voices'], queryFn: () => api.voices(projectId) })
  const rules = useQuery({ queryKey: ['p', projectId, 'rules'], queryFn: () => api.rules(projectId) })
  const tree = useQuery({ queryKey: ['p', projectId, 'tree'], queryFn: () => api.tree(projectId) })

  const voiceList = useMemo(() => voices.data?.voices ?? [], [voices.data])
  const files = useMemo(() => (tree.data?.files ?? []).map((f) => f.file), [tree.data])
  const everyone = useMemo(() => speakers.data?.speakers ?? [], [speakers.data])
  const nameOf = (who: string) => {
    const s = everyone.find((x) => x.who === who)
    return s ? speakerTitle(s) : who
  }
  const needle = find.trim().toLowerCase()
  const listed = scene ? inScene.data?.speakers ?? [] : everyone
  // Alphabetical, with narration first: it isn't a character and everyone needs it.
  const shown = listed.filter((s) =>
    s.speakable > 0
    && (!onlyNeeding || s.unassigned > 0)
    && (!needle || speakerTitle(s).toLowerCase().includes(needle) || s.who.toLowerCase().includes(needle)))
    .sort((a, b) => Number(b.who === '') - Number(a.who === '')
      || sortName(a).localeCompare(sortName(b), undefined, { sensitivity: 'base', numeric: true }))
  const current = everyone.find((s) => s.who === selected)
  const here = scene ? inScene.data?.speakers.find((s) => s.who === selected) : undefined
  const unusedVoices = voiceList.filter((v) => v.cast.length === 0)
  const unusedVoice = unused === null ? undefined : voiceList.find((v) => v.id === unused)
  const pickCharacter = (who: string) => { setSelected(who); setUnused(null) }

  return (
    <div className="cast">
      <aside className="cast-list">
        <div className="cast-tools">
          <select value={scene} onChange={(e) => setScene(e.target.value)} aria-label="Scene">
            <option value="">Every scene</option>
            {(tree.data?.files ?? []).map((f) => (
              <optgroup key={f.file} label={f.file.replace(/^game\//, '')}>
                {f.labels.map((l) => <option key={l.label} value={l.label}>{l.label}</option>)}
              </optgroup>
            ))}
          </select>
          <input type="search" placeholder="Find a character" value={find} onChange={(e) => setFind(e.target.value)} />
          <label className="check">
            <input type="checkbox" checked={onlyNeeding} onChange={(e) => setOnlyNeeding(e.target.checked)} />
            Only those with lines that have no voice
          </label>
        </div>
        <div className="cast-scroll">
          {shown.map((s) => {
            const names = s.roster.map((id) => voiceList.find((v) => v.id === id)?.name ?? '?')
            return (
              <button key={s.who} className={`cast-row ${s.who === selected && !unusedVoice ? 'on' : ''}`}
                onClick={() => pickCharacter(s.who)}>
                <span className="swatch" style={{ background: s.who ? s.color ?? 'transparent' : 'transparent' }} />
                <span className="cast-name">{s.who === '' ? <em>{speakerTitle(s)}</em> : speakerTitle(s)}</span>
                <span className="muted small">{s.speakable.toLocaleString()}</span>
                <span className={`small ${names.length ? '' : 'needs'}`}>
                  {names.join(', ') || 'needs a voice'}
                  {names.length > 0 && s.unassigned > 0 && <span className="muted"> + {s.unassigned.toLocaleString()} unset</span>}
                </span>
              </button>
            )
          })}
          {(scene ? inScene.data : speakers.data) && shown.length === 0 && <p className="muted pad">No characters match.</p>}
          {unusedVoices.length > 0 && (
            <>
              <h4 className="cast-group">Voices not given to anyone yet</h4>
              {unusedVoices.map((v) => (
                <button key={v.id} className={`cast-row voice-row ${v.id === unusedVoice?.id ? 'on' : ''}`} onClick={() => setUnused(v.id)}>
                  <span className="cast-name">{v.name}</span>
                  <span className="muted small">{v.speakable_lines.toLocaleString()} lines</span>
                  <span className="muted small">{v.versions.some((x) => x.is_current) ? 'has a clip' : 'no clip yet'}</span>
                </button>
              ))}
            </>
          )}
        </div>
      </aside>
      {unusedVoice
        ? <UnusedVoicePanel key={unusedVoice.id} projectId={projectId} voice={unusedVoice} speakers={everyone}
            onGiven={(who) => { pickCharacter(who); setVoiceSel(unusedVoice.id) }} />
        : current
          ? <CharacterPanel key={current.who} projectId={projectId} speaker={current} here={here} scene={scene}
              voices={voiceList} rules={rules.data?.rules ?? []} files={files}
              voiceSel={voiceSel} onVoice={setVoiceSel} nameOf={nameOf} />
          : (
            <section className="cast-detail">
              <h2>Who voices what</h2>
              <p>
                Pick a character to give them a voice. Each voice copies a short reference clip, and the clip decides
                how the character sounds everywhere, so this is where most of the care goes.
              </p>
              <p className="muted">
                Lines with no speaker are narration: they can go to a narrator, or to a character as inner thoughts,
                and differently in different scenes. Choose a scene above to see just the characters in it.
              </p>
            </section>
          )}
    </div>
  )
}
