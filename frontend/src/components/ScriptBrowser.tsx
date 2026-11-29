import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, STATUS_LABEL, STATUS_ORDER } from '../api'
import type { Counts, LineFilters, Status, TreeFile } from '../api'
import { useStored } from '../hooks'
import { ProgressBar } from './bits'
import BulkPanel from './BulkPanel'
import GenerateBar from './GenerateBar'
import LineDetailPanel from './LineDetailPanel'
import LineTable from './LineTable'
import { DirectorBrief } from './SceneTools'

type Scope = { file?: string; label?: string }

function shortFile(file: string): string {
  return file.replace(/^game\//, '')
}

function Tree({ projectId, files, scope, onScope }: {
  projectId: string; files: TreeFile[]; scope: Scope; onScope: (s: Scope) => void
}) {
  const [find, setFind] = useState('')
  const [openList, setOpenList] = useStored<string[]>(`script:${projectId}:open`, [])
  const open = useMemo(() => new Set(openList), [openList])
  const needle = find.trim().toLowerCase()

  // A search matches file names and label names; a file whose labels match opens.
  const shown = useMemo(() => {
    if (!needle) return files.map((f) => ({ f, labels: f.labels, forced: false }))
    const out = []
    for (const f of files) {
      const labels = f.labels.filter((l) => l.label.toLowerCase().includes(needle))
      if (labels.length) out.push({ f, labels, forced: true })
      else if (f.file.toLowerCase().includes(needle)) out.push({ f, labels: f.labels, forced: false })
    }
    return out
  }, [files, needle])

  const toggle = (file: string) => {
    const next = new Set(open)
    if (next.has(file)) next.delete(file)
    else next.add(file)
    setOpenList([...next])
  }

  return (
    <aside className="tree">
      <input className="tree-find" type="search" placeholder="Find a file or label" value={find}
        onChange={(e) => setFind(e.target.value)} />
      <div className="tree-scroll">
        <button className={`tree-row ${!scope.file ? 'on' : ''}`} onClick={() => onScope({})}>
          <span className="tree-name">All files</span>
        </button>
        {shown.map(({ f, labels, forced }) => {
          const expanded = forced || open.has(f.file)
          return (
            <div key={f.file}>
              <div className={`tree-row ${scope.file === f.file && !scope.label ? 'on' : ''}`}>
                <button className="twisty" aria-label={expanded ? 'Collapse' : 'Expand'}
                  aria-expanded={expanded} onClick={() => toggle(f.file)}>
                  {expanded ? '▾' : '▸'}
                </button>
                <button className="tree-name" title={f.file} onClick={() => onScope({ file: f.file })}>
                  {shortFile(f.file)}
                </button>
                <ProgressBar counts={f.counts} />
              </div>
              {expanded && labels.map((l) => (
                <button key={l.label}
                  className={`tree-row tree-label ${scope.file === f.file && scope.label === l.label ? 'on' : ''}`}
                  onClick={() => onScope({ file: f.file, label: l.label })}>
                  <span className="tree-name" title={l.label}>{l.label}</span>
                  <ProgressBar counts={l.counts} />
                </button>
              ))}
            </div>
          )
        })}
        {shown.length === 0 && <p className="muted pad">Nothing matches.</p>}
      </div>
    </aside>
  )
}

function scopeCounts(files: TreeFile[], scope: Scope): Counts {
  const sum: Counts = {}
  const add = (c: Counts) => {
    for (const s of STATUS_ORDER) sum[s] = (sum[s] ?? 0) + (c[s] ?? 0)
  }
  for (const f of files) {
    if (scope.file && f.file !== scope.file) continue
    if (!scope.label) add(f.counts)
    else for (const l of f.labels) if (l.label === scope.label) add(l.counts)
  }
  return sum
}

export default function ScriptBrowser({ projectId }: { projectId: string }) {
  // Kept while the app is open, so a look at another tab doesn't lose your place.
  const at = `script:${projectId}`
  const [scope, setScope] = useStored<Scope>(`${at}:scope`, {})
  const [statuses, setStatuses] = useStored<Status[]>(`${at}:statuses`, [])
  const [who, setWho] = useStored(`${at}:who`, '*')
  const [voice, setVoice] = useStored(`${at}:voice`, '')
  const [search, setSearch] = useStored(`${at}:search`, '')
  const [q, setQ] = useState(search.trim())
  const [selected, setSelected] = useStored<number | null>(`${at}:selected`, null)
  const [briefOpen, setBriefOpen] = useStored(`${at}:brief`, false)
  const [pickedList, setPicked] = useStored<number[]>(`${at}:picked`, [])
  const picked = useMemo(() => new Set(pickedList), [pickedList])

  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim()), 300)
    return () => clearTimeout(t)
  }, [search])

  const tree = useQuery({ queryKey: ['p', projectId, 'tree'], queryFn: () => api.tree(projectId) })
  const speakers = useQuery({ queryKey: ['p', projectId, 'speakers'], queryFn: () => api.speakers(projectId) })
  const voices = useQuery({ queryKey: ['p', projectId, 'voices'], queryFn: () => api.voices(projectId) })

  const filters: LineFilters = useMemo(() => ({
    ...scope, status: statuses, who: who === '*' ? undefined : who, voice: voice || undefined, q: q || undefined,
  }), [scope, statuses, who, voice, q])

  // A selection belongs to the lines on screen: new filters start a new one.
  const filterKey = JSON.stringify(filters)
  const pickedFor = useRef(filterKey)
  useEffect(() => {
    if (pickedFor.current === filterKey) return
    pickedFor.current = filterKey
    setPicked([])
  }, [filterKey, setPicked])

  const files = useMemo(() => tree.data?.files ?? [], [tree.data])
  const counts = useMemo(() => scopeCounts(files, scope), [files, scope])
  const voiceNames = useMemo(
    () => Object.fromEntries((voices.data?.voices ?? []).map((v) => [v.id, v.name])), [voices.data])
  const speakerInfo = useMemo(
    () => Object.fromEntries((speakers.data?.speakers ?? []).map((s) => [s.who, s])), [speakers.data])

  const toggleStatus = (s: Status) =>
    setStatuses(statuses.includes(s) ? statuses.filter((x) => x !== s) : [...statuses, s])

  return (
    <div className="browser">
      <Tree projectId={projectId} files={files} scope={scope} onScope={(s) => { setScope(s); setSelected(null) }} />
      <section className="lines">
        <div className="filters">
          <div className="scope">
            <strong>{scope.file ? shortFile(scope.file) : 'All files'}</strong>
            {scope.label && <> › <strong>{scope.label}</strong></>}
          </div>
          <div className="status-filters" role="group" aria-label="Filter by status">
            {STATUS_ORDER.filter((s) => (s !== 'approved' && s !== 'flagged') || counts[s]).map((s) => (
              <button key={s} className={`chip chip-${s} ${statuses.includes(s) ? 'on' : ''}`}
                aria-pressed={statuses.includes(s)} onClick={() => toggleStatus(s)}>
                {STATUS_LABEL[s]} <span className="n">{(counts[s] ?? 0).toLocaleString()}</span>
              </button>
            ))}
          </div>
          <select value={who} onChange={(e) => setWho(e.target.value)} aria-label="Speaker">
            <option value="*">Every speaker</option>
            {speakers.data?.speakers.map((s) => (
              <option key={s.who} value={s.who}>
                {s.who === '' ? 'Narration (no speaker)' : `${s.display_name ?? s.who} (${s.who})`} · {s.lines.toLocaleString()}
              </option>
            ))}
          </select>
          <select value={voice} onChange={(e) => setVoice(e.target.value)} aria-label="Voice">
            <option value="">Any voice</option>
            {voices.data?.voices.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
            <option value="none">No voice yet</option>
          </select>
          <input type="search" placeholder="Search the text" value={search}
            onChange={(e) => setSearch(e.target.value)} />
        </div>
        <GenerateBar key={`${scope.file}/${scope.label}`} projectId={projectId} filters={filters} scope={scope} counts={counts}
          onBrief={() => setBriefOpen(true)} />
        {scope.file && (
          <DirectorBrief key={scope.label ?? ''} projectId={projectId} label={scope.label}
            open={briefOpen} onOpen={setBriefOpen} />
        )}
        <LineTable projectId={projectId} filters={filters} selected={selected} onSelect={setSelected}
          picked={picked} onPick={setPicked} voiceNames={voiceNames} speakers={speakerInfo} />
      </section>
      {pickedList.length > 1 && (
        <BulkPanel projectId={projectId} ids={pickedList} voices={voices.data?.voices ?? []}
          speakers={speakerInfo} onClear={() => setPicked([])} />
      )}
      {pickedList.length <= 1 && selected !== null && (
        <LineDetailPanel projectId={projectId} lineId={selected} voices={voices.data?.voices ?? []}
          speakers={speakerInfo} onClose={() => setSelected(null)} />
      )}
    </div>
  )
}
