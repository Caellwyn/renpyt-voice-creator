import { useEffect, useMemo, useRef } from 'react'
import { keepPreviousData, useQueries, useQuery } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { api, MOST_PICKED, PAGE_SIZE } from '../api'
import type { Line, LineFilters, Speaker } from '../api'
import { speakerName } from '../format'
import { recall, remember } from '../hooks'
import { StatusChip } from './bits'

const ROW_HEIGHT = 34

/** What a key does to the line in the panel: play or pause it, approve or
 *  unlock it, reject its clip, make another take. */
export type LineKey = 'play' | 'approve' | 'reject' | 'retake'
const KEYS: Record<string, LineKey> = { ' ': 'play', a: 'approve', x: 'reject', r: 'retake' }

type Props = {
  projectId: string
  filters: LineFilters
  selected: number | null
  onSelect: (id: number) => void
  picked: Set<number>
  onPick: (ids: number[]) => void
  voiceNames: Record<number, string>
  speakers: Record<string, Speaker>
  /** The line being played, to mark it. */
  playing: number | null
  /** A row to bring into view; `n` changes each time, so the same row can be asked for again. */
  scrollTo: { index: number; n: number } | null
  onKey: (line: Line, key: LineKey) => void
  onClose: () => void
}

/** The lines matching the filters. Only the pages on screen are loaded, so a
 *  300,000-line game scrolls like a short one. */
export default function LineTable({
  projectId, filters, selected, onSelect, picked, onPick, voiceNames, speakers, playing, scrollTo, onKey, onClose,
}: Props) {
  const scroller = useRef<HTMLDivElement>(null)
  const key = ['p', projectId, 'lines', filters] as const
  // Where the list was scrolled to, for these filters, the last time it was on screen.
  const filterKey = JSON.stringify(filters)
  const scrollKey = `script:${projectId}:scroll`
  const startAt = useRef(recall<{ filters: string; top: number }>(scrollKey, { filters: '', top: 0 }))

  const first = useQuery({
    queryKey: [...key, 0],
    queryFn: () => api.lines(projectId, filters, 0),
    placeholderData: keepPreviousData,
  })
  const total = first.data?.total ?? 0

  const virtualizer = useVirtualizer({
    count: total,
    getScrollElement: () => scroller.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 12,
    initialOffset: startAt.current.filters === filterKey ? startAt.current.top : 0,
  })
  const items = virtualizer.getVirtualItems()

  const pages = useMemo(() => {
    if (!items.length) return [0]
    const from = Math.floor(items[0].index / PAGE_SIZE)
    const to = Math.floor(items[items.length - 1].index / PAGE_SIZE)
    return Array.from({ length: to - from + 1 }, (_, i) => from + i)
  }, [items])

  const loaded = useQueries({
    queries: pages.map((page) => ({
      queryKey: [...key, page],
      queryFn: () => api.lines(projectId, filters, page),
      staleTime: 30_000,
    })),
  })
  const rows = new Map<number, Line>()
  loaded.forEach((q, i) => q.data?.lines.forEach((line, j) => rows.set(pages[i] * PAGE_SIZE + j, line)))

  // New filters start from the top; the filters the list opened with keep their place.
  const shownFor = useRef(filterKey)
  useEffect(() => {
    if (shownFor.current === filterKey) return
    shownFor.current = filterKey
    scroller.current?.scrollTo({ top: 0 })
    remember(scrollKey, { filters: filterKey, top: 0 })
  }, [filterKey, scrollKey])

  useEffect(() => {
    if (scrollTo) virtualizer.scrollToIndex(scrollTo.index, { align: 'auto' })
  }, [scrollTo, virtualizer])

  // Where a shift-click range starts: the row last clicked without shift.
  const anchor = useRef<number | null>(null)

  /** The IDs of rows from..to, fetching any that aren't loaded. */
  const idsBetween = async (from: number, to: number): Promise<number[]> => {
    const have = []
    for (let i = from; i <= to; i++) {
      const line = rows.get(i)
      if (!line) return (await api.lineIds(projectId, filters, from, Math.min(to - from + 1, MOST_PICKED))).ids
      have.push(line.id)
    }
    return have
  }

  const pickAll = async () => {
    const all = await api.lineIds(projectId, filters, 0, MOST_PICKED)
    if (all.total > MOST_PICKED) {
      window.alert(`These filters show ${all.total.toLocaleString()} lines. A selection can hold ${MOST_PICKED.toLocaleString()}; narrow the filters first.`)
      return
    }
    onPick(all.ids)
  }

  const click = async (e: React.MouseEvent, index: number, line: Line, toggle = false) => {
    if (e.shiftKey && anchor.current !== null) {
      e.preventDefault()
      const ids = await idsBetween(Math.min(anchor.current, index), Math.max(anchor.current, index))
      onPick(e.ctrlKey || e.metaKey ? [...new Set([...picked, ...ids])] : ids)
      return
    }
    anchor.current = index
    if (toggle || e.ctrlKey || e.metaKey) {
      // Starting from one open line, Ctrl-click adds to it.
      const base = picked.size ? [...picked] : selected !== null ? [selected] : []
      const next = base.includes(line.id) ? base.filter((id) => id !== line.id) : [...base, line.id]
      onPick(next)
      if (next.length === 1) onSelect(next[0])
      return
    }
    onPick([line.id])
    onSelect(line.id)
  }

  const move = (delta: number) => {
    const at = [...rows.entries()].find(([, line]) => line.id === selected)?.[0]
    const next = at === undefined ? items[0]?.index : at + delta
    const line = next === undefined ? undefined : rows.get(next)
    if (line && next !== undefined) {
      anchor.current = next
      onPick([line.id])
      onSelect(line.id)
      virtualizer.scrollToIndex(next)
    }
  }

  return (
    <div className="table">
      <div className="thead trow" role="row">
        <span>
          <input type="checkbox" aria-label={picked.size ? 'Clear the selection' : 'Select every line shown'}
            title={picked.size ? 'Clear the selection' : 'Select every line shown'}
            checked={picked.size > 1} ref={(el) => { if (el) el.indeterminate = picked.size === 1 }}
            onChange={() => (picked.size ? onPick([]) : pickAll())} />
        </span>
        <span>Line</span><span>Speaker</span><span>Voice</span><span>Text</span><span>Status</span><span>Direction</span>
      </div>
      <div className="tbody" ref={scroller} tabIndex={0} role="grid" aria-rowcount={total}
        aria-label="Script lines"
        onScroll={(e) => remember(scrollKey, { filters: filterKey, top: e.currentTarget.scrollTop })}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); move(1) }
          else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1) }
          else if (e.key === 'Escape') {
            e.preventDefault()
            if (picked.size > 1) onPick(selected !== null ? [selected] : [])
            else onClose()
          } else if (e.key.toLowerCase() === 'a' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); pickAll() }
          else if (!e.ctrlKey && !e.metaKey && !e.altKey && KEYS[e.key.toLowerCase()]) {
            // Plain keys act on the line in the panel; held keys don't repeat the action.
            e.preventDefault()
            const line = [...rows.values()].find((l) => l.id === selected)
            if (line && !e.repeat && picked.size <= 1) onKey(line, KEYS[e.key.toLowerCase()])
          }
        }}>
        <div style={{ height: virtualizer.getTotalSize(), position: 'relative' }}>
          {items.map((item) => {
            const line = rows.get(item.index)
            const style = { transform: `translateY(${item.start}px)`, height: ROW_HEIGHT }
            if (!line) return <div key={item.key} className="trow loading" style={style} />
            const speaker = speakers[line.who]
            const many = picked.size > 1
            const isPicked = many ? picked.has(line.id) : line.id === selected
            return (
              <div key={item.key} role="row" style={style} aria-selected={isPicked}
                className={`trow ${isPicked ? (many ? 'picked' : 'on') : ''} ${line.status === 'skipped' ? 'skipped' : ''} ${line.id === playing ? 'playing' : ''}`}
                onClick={(e) => click(e, item.index, line)}>
                <span className="pick" onClick={(e) => { e.stopPropagation(); click(e, item.index, line, true) }}>
                  <input type="checkbox" checked={isPicked} readOnly tabIndex={-1} aria-label={`Select line ${line.line_no}`} />
                </span>
                <span className="num" title={`${line.file}:${line.line_no}`}>{line.line_no}</span>
                <span className="who" style={speaker?.color && line.who ? { borderLeftColor: speaker.color } : undefined}
                  title={line.who || undefined}>
                  {line.who === '' ? <em>{speakerName(line, speakers)}</em> : speakerName(line, speakers)}
                </span>
                <span className="voice">{line.voice_id ? voiceNames[line.voice_id] : <span className="muted">none</span>}</span>
                <span className="text" title={line.text}>
                  {line.text}
                  {line.flags.filter((f) => f !== 'tags').map((f) => <span key={f} className="flag">{f}</span>)}
                </span>
                <span className="status-cell">
                  <StatusChip status={line.status} />
                  {line.status === 'voiced' && (line.checked
                    ? <span className="checked" title="Checked by Whisper: it heard the right words">✓</span>
                    : <span className="unchecked" title="Not checked: nobody has listened to this clip yet">?</span>)}
                  {line.status === 'approved' && <span className="checked" title="Approved by you">✓✓</span>}
                </span>
                <span className="direction" title={line.direction ?? undefined}>{line.direction}</span>
              </div>
            )
          })}
        </div>
        {first.isSuccess && total === 0 && <p className="muted pad">No lines match these filters.</p>}
        {first.isError && <p className="error pad">{first.error.message}</p>}
      </div>
      <div className="tfoot muted small">
        {first.data ? `${total.toLocaleString()} lines` : 'Loading…'}
        {picked.size > 1 && ` · ${picked.size.toLocaleString()} selected`}
      </div>
    </div>
  )
}
