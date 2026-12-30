import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ArrowDown, ArrowUp, Copy } from 'lucide-react'
import { cx } from '../components/shared/classNames'
import { drawnRows, rowAfter } from '../../shared/backlog/backlogRows'
import { headBox, marksAfter } from '../../shared/backlog/marks'
import { rowWords } from '../../shared/backlog/backlogText'
import { partnersOf, type Pair } from '../../shared/backlog/sameProblem'
import type { BacklogColumn, BacklogSort } from '../../shared/backlog/backlogView'
import type { BacklogRow } from '../../shared/backlogShapes'
import { ImpactPill, StatePill, TypeWord } from './BacklogPills'

export interface BacklogTableProps {
  rows: readonly BacklogRow[]
  pairs: readonly Pair[]
  sort: BacklogSort | null
  marks: readonly string[]
  openItem: string | null
  isNarrow: boolean
  now: Date
  onSort: (column: BacklogColumn) => void
  onMark: (marks: string[]) => void
  onOpen: (item: string) => void
}

/** The stylesheet gives every row this height, so that the drawn part can be worked out. */
const ROW_HEIGHT = 55

const COLUMNS: readonly [BacklogColumn, string][] = [
  ['number', 'No.'], ['title', 'Item'], ['type', 'Type'], ['impact', 'Impact'], ['state', 'State'], ['seen', 'Seen'], ['age', 'Age'], ['checked', 'Checked']
]
const NARROW: readonly BacklogColumn[] = ['number', 'title', 'impact']

/** A focused row that is no longer drawn hands the focus to the frame, and the keys go on from there. */
export function BacklogTable({ rows, pairs, sort, marks, openItem, isNarrow, now, onSort, onMark, onOpen }: BacklogTableProps) {
  const frame = useRef<HTMLDivElement>(null)
  const [seen, setSeen] = useState({ top: 0, height: 600 })
  const [current, setCurrent] = useState<string | null>(null)
  const hasFocus = useRef(false)
  const goToRow = useRef(false)

  const at = Math.max(0, rows.findIndex(({ item }) => item === current))
  const { first, last } = drawnRows(rows.length, ROW_HEIGHT, seen.top, seen.height)
  const shown = rows.map(({ item }) => item)
  const columns = isNarrow ? COLUMNS.filter(([column]) => NARROW.includes(column)) : COLUMNS
  const head = headBox(shown, marks)

  useLayoutEffect(() => {
    const box = frame.current
    if (!box) return
    const look = (): void => setSeen({ top: box.scrollTop, height: box.clientHeight })
    look()
    const watch = new ResizeObserver(look)
    watch.observe(box)
    return () => watch.disconnect()
  }, [])

  useLayoutEffect(() => {
    if (goToRow.current) {
      const row = frame.current?.querySelector<HTMLElement>('tr[tabindex="0"]')
      if (row) {
        goToRow.current = false
        row.focus({ preventScroll: true })
      }
    } else if (hasFocus.current && document.activeElement === document.body) frame.current?.focus({ preventScroll: true })
  })

  function goTo(place: number): void {
    const box = frame.current
    if (!box) return
    const headHeight = box.querySelector('thead')?.clientHeight ?? 0
    const top = place * ROW_HEIGHT
    if (top < box.scrollTop) box.scrollTop = top
    else if (top + ROW_HEIGHT + headHeight > box.scrollTop + box.clientHeight) box.scrollTop = top + ROW_HEIGHT + headHeight - box.clientHeight
    goToRow.current = true
    setSeen({ top: box.scrollTop, height: box.clientHeight })
    setCurrent(rows[place].item)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLElement>): void {
    const { key, shiftKey, target } = event
    if (target !== frame.current && !(target as HTMLElement).matches('tr')) return
    const next = event.ctrlKey || event.metaKey || event.altKey ? null : rowAfter(key, at, rows.length)
    const after = marksAfter({ key, isShift: shiftKey, isCommand: event.ctrlKey || event.metaKey }, at, shown, marks)
    if (next === null && after === null && key !== 'Enter') return
    event.preventDefault()
    if (after) onMark(after)
    if (next !== null) goTo(next)
    else if (key === 'Enter' && rows[at]) onOpen(rows[at].item)
  }

  return (
    <div
      ref={frame}
      className="cfab-backlog-frame"
      tabIndex={at >= first && at < last ? -1 : 0}
      onScroll={(event) => setSeen({ top: event.currentTarget.scrollTop, height: event.currentTarget.clientHeight })}
      onFocus={() => { hasFocus.current = true }}
      onBlur={(event) => { if (event.relatedTarget !== null || event.target.isConnected) hasFocus.current = false }}
      onKeyDown={handleKeyDown}
    >
      <table className={cx('cfab-backlog-table', isNarrow && 'cfab-backlog-table--narrow')} aria-label="Items" aria-rowcount={rows.length + 1}>
        <thead>
          <tr aria-rowindex={1}>
            <th className="cfab-backlog-table__box">
              <input
                type="checkbox"
                aria-label="Select all shown items"
                checked={head === 'on'}
                ref={(box) => { if (box) box.indeterminate = head === 'mixed' }}
                onChange={() => onMark(head === 'on' ? marks.filter((item) => !shown.includes(item)) : [...new Set([...marks, ...shown])])}
              />
            </th>
            {columns.map(([column, label]) => (
              <th key={column} className={`cfab-backlog-table__${column}`} aria-sort={sort?.column === column ? (sort.isDown ? 'descending' : 'ascending') : 'none'}>
                <button type="button" className="cfab-backlog-table__sort" onClick={() => onSort(column)}>
                  {label}
                  {sort?.column === column && (sort.isDown ? <ArrowDown size={11} aria-hidden="true" /> : <ArrowUp size={11} aria-hidden="true" />)}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {first > 0 && <tr aria-hidden="true" style={{ height: first * ROW_HEIGHT }} />}
          {rows.slice(first, last).map((row, index) => {
            const words = rowWords(row, partnersOf(row, pairs), now)
            const isMarked = marks.includes(row.item)
            const cells: Record<BacklogColumn, React.ReactNode> = {
              number: <span className="cfab-backlog-mono">{row.number}</span>,
              title: (
                <>
                  <div className="cfab-backlog-table__name" title={row.title}>{row.title}</div>
                  <div className="cfab-backlog-table__under">
                    {words.place && <span className="cfab-backlog-mono" title={words.place}>{words.place}</span>}
                    {words.maybe && <span className="cfab-backlog-table__maybe"><Copy size={11} aria-hidden="true" /> {words.maybe}</span>}
                    {words.isOpenAgain && <span>open again</span>}
                  </div>
                </>
              ),
              type: <TypeWord type={row.type} unsure={words.unsure} />,
              impact: <ImpactPill impact={row.impact} />,
              state: <StatePill state={row.state} />,
              seen: words.seen, age: words.age, checked: <span className="cfab-backlog-muted">{words.checked}</span>
            }
            return (
              <tr
                key={row.item}
                aria-label={words.name}
                aria-rowindex={first + index + 2}
                aria-selected={isMarked}
                tabIndex={first + index === at ? 0 : -1}
                className={cx('cfab-backlog-table__row', row.item === openItem && 'cfab-backlog-table__row--open')}
                data-item={row.item}
                onFocus={(event) => { if (event.target === event.currentTarget) setCurrent(row.item) }}
                onClick={() => { setCurrent(row.item); onOpen(row.item) }}
              >
                <td className="cfab-backlog-table__box" onClick={(event) => event.stopPropagation()}>
                  <input
                    type="checkbox"
                    aria-label={`Select item ${row.number}`}
                    checked={isMarked}
                    onChange={() => onMark(isMarked ? marks.filter((item) => item !== row.item) : [...marks, row.item])}
                  />
                </td>
                {columns.map(([column]) => <td key={column}>{cells[column]}</td>)}
              </tr>
            )
          })}
          {last < rows.length && <tr aria-hidden="true" style={{ height: (rows.length - last) * ROW_HEIGHT }} />}
        </tbody>
      </table>
    </div>
  )
}
