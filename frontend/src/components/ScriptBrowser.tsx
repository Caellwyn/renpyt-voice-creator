import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, STATUS_LABEL, STATUS_ORDER } from '../api'
import type { Counts, Line, LineFilters, Status, TreeFile } from '../api'
import { useProjectMutation, useStored } from '../hooks'
import { ErrorNote, ProgressBar } from './bits'
import BulkPanel from './BulkPanel'
import GenerateBar from './GenerateBar'
import LineDetailPanel from './LineDetailPanel'
import LineTable from './LineTable'
import type { LineKey } from './LineTable'
import { useGuide } from '../guide'
import { DirectorBrief } from './SceneTools'

type Scope = { file?: string; label?: string }

function shortFile(file: string): string {
  return file.replace(/^game\//, '')
}

function Tree({ projectId, files, scope, onScope, onHide }: {
  projectId: string; files: TreeFile[]; scope: Scope; onScope: (s: Scope) => void; onHide: () => void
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
      <div className="tree-head">
        <input className="tree-find" type="search" placeholder="Find a file or label" value={find}
          onChange={(e) => setFind(e.target.value)} />
        <button className="tree-toggle" onClick={onHide} title="Hide the files and scenes, for more room"
          aria-label="Hide the files and scenes">«</button>
      </div>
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

export default function ScriptBrowser({ projectId, openLine }: { projectId: string; openLine?: number }) {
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
  const [treeShown, setTreeShown] = useStored(`${at}:tree`, true)
  const [wideChoice, setWide] = useStored(`${at}:wide`, false)
  const guide = useGuide(projectId)
  const { learn } = guide

  // A link to one line (the old Lab tab's) opens it, with room to work on it.
  useEffect(() => {
    if (openLine === undefined) return
    setPicked([])
    setSelected(openLine)
    setWide(true)
    window.history.replaceState(null, '', `#/p/${encodeURIComponent(projectId)}`)
  }, [openLine, projectId, setPicked, setSelected, setWide])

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

  // Playing: one line (Space), or every line shown, one after another (Play).
  // Each start is a new turn; steps left over from an older turn are dropped.
  const player = useRef<HTMLAudioElement>(null)
  const turn = useRef(0)
  const scrolls = useRef(0)
  const [playing, setPlaying] = useState<{ id: number; all: boolean } | null>(null)
  const [scrollTo, setScrollTo] = useState<{ index: number; n: number } | null>(null)

  const stop = useCallback(() => {
    turn.current++
    player.current?.pause()
    setPlaying(null)
  }, [])

  const step = useCallback(async (from: { start?: number; after?: number }, mine: number) => {
    const r = await api.nextClip(projectId, filters, from).catch(() => null)
    if (mine !== turn.current) return
    const line = r?.line
    if (!line || r?.index == null) { stop(); return }
    if (!line.audio) { void step({ after: line.id }, mine); return }
    setPicked([])
    setSelected(line.id)
    setScrollTo({ index: r.index, n: ++scrolls.current })
    setPlaying({ id: line.id, all: true })
    const audio = player.current
    if (!audio) return
    audio.src = line.audio
    audio.onended = () => { if (mine === turn.current) void step({ after: line.id }, mine) }
    audio.play().catch(() => { if (mine === turn.current) stop() })
  }, [projectId, filters, stop, setPicked, setSelected])

  const playAll = () => {
    learn('played')
    void step(selected !== null ? { start: selected } : {}, ++turn.current)
    document.querySelector<HTMLElement>('.tbody')?.focus()      // so the keys act on what's playing
  }

  const playOne = (line: Line) => {
    const audio = player.current
    if (!audio || !line.audio) return
    if (playing?.id === line.id && !audio.paused) { stop(); return }
    learn('played')
    const mine = ++turn.current
    audio.src = line.audio
    audio.onended = () => { if (mine === turn.current) setPlaying(null) }
    setPlaying({ id: line.id, all: false })
    audio.play().catch(() => { if (mine === turn.current) setPlaying(null) })
  }

  // Any other clip starting stops ours (main.tsx pauses it); so do new filters.
  useEffect(() => {
    const other = (e: Event) => { if (e.target !== player.current) { turn.current++; setPlaying(null) } }
    document.addEventListener('play', other, true)
    return () => document.removeEventListener('play', other, true)
  }, [])
  useEffect(() => { stop() }, [filterKey, stop])

  const takeAction = useProjectMutation(projectId, ({ take, action }: { take: number; action: 'approve' | 'unapprove' | 'reject' }) =>
    api.takeAction(projectId, take, action))
  const retake = useProjectMutation(projectId, (lineId: number) =>
    api.generate(projectId, { filter: { line_ids: [lineId] }, which: 'all', check: false }))
  const onKey = (line: Line, key: LineKey) => {
    if (key === 'play') playOne(line)
    else if (key === 'approve' && line.take_id) {
      takeAction.mutate({ take: line.take_id, action: line.status === 'approved' ? 'unapprove' : 'approve' })
    } else if (key === 'reject' && line.take_id && line.status !== 'approved') {
      takeAction.mutate({ take: line.take_id, action: 'reject' })
    } else if (key === 'retake' && line.status !== 'approved' && line.status !== 'skipped') retake.mutate(line.id)
  }

  // With more room for one line, the tree and the scene's tools fold away.
  const wide = wideChoice && selected !== null && pickedList.length <= 1

  return (
    <div className={`browser ${wide ? 'wide' : ''}`}>
      <audio ref={player} hidden />
      {wide ? null : treeShown
        ? <Tree projectId={projectId} files={files} scope={scope} onScope={(s) => { setScope(s); setSelected(null) }}
            onHide={() => setTreeShown(false)} />
        : (
          <aside className="tree collapsed">
            <button className="tree-toggle" onClick={() => setTreeShown(true)} title="Show the files and scenes"
              aria-label="Show the files and scenes">»</button>
          </aside>
        )}
      <section className="lines">
        <div className="filters">
          <div className="scope">
            <strong>{scope.file ? shortFile(scope.file) : 'All files'}</strong>
            {scope.label && <> › <strong>{scope.label}</strong></>}
          </div>
          <button className="play-all" data-guide="play" onClick={() => (playing?.all ? stop() : playAll())}
            title={playing?.all ? 'Stop playing'
              : 'Play the lines shown that have clips, one after another, from the selected line. Space plays or pauses one line.'}>
            {playing?.all ? '■ Stop' : '▶ Play'}
          </button>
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
        {wide
          ? (
            <p className="muted small folded">
              Voicing and directing the scene are folded away while the line has more room.{' '}
              <button className="link" onClick={() => setWide(false)}>Show them</button>
            </p>
          )
          : (
            <>
              <GenerateBar key={filterKey} projectId={projectId} filters={filters} scope={scope} counts={counts}
                onBrief={() => setBriefOpen(true)} directions={guide.directions} />
              {scope.file && guide.directions && (
                <DirectorBrief key={scope.label ?? ''} projectId={projectId} label={scope.label}
                  open={briefOpen} onOpen={setBriefOpen} />
              )}
            </>
          )}
        {(takeAction.isError || retake.isError) && (
          <div className="pad-x"><ErrorNote error={takeAction.error ?? retake.error} /></div>
        )}
        <LineTable projectId={projectId} filters={filters} selected={selected} onSelect={setSelected}
          picked={picked} onPick={setPicked} voiceNames={voiceNames} speakers={speakerInfo}
          playing={playing?.id ?? null} scrollTo={scrollTo} onKey={onKey} onClose={() => setSelected(null)} />
      </section>
      {pickedList.length > 1 && (
        <BulkPanel projectId={projectId} ids={pickedList} voices={voices.data?.voices ?? []}
          speakers={speakerInfo} onClear={() => setPicked([])} directions={guide.directions} />
      )}
      {pickedList.length <= 1 && selected !== null && (
        <LineDetailPanel key={selected} projectId={projectId} lineId={selected} voices={voices.data?.voices ?? []}
          speakers={speakerInfo} onClose={() => setSelected(null)} wide={wide} onWide={setWide} />
      )}
    </div>
  )
}
