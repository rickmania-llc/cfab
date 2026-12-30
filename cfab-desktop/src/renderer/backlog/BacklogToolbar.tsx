import { useState, type ReactNode } from 'react'
import { SlidersHorizontal } from 'lucide-react'
import { SearchField } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { capital, stateChoices } from '../../shared/backlog/backlogRows'
import { IMPACTS, TYPES, type BacklogFilter } from '../../shared/backlog/backlogView'
import type { BacklogRow } from '../../shared/backlogShapes'

export interface BacklogToolbarProps {
  rows: readonly BacklogRow[]
  filter: BacklogFilter
  words: string
  /** Beside an open item only what the list needs most is shown. */
  isNarrow: boolean
  onFilterChange: (filter: BacklogFilter) => void
  onWordsChange: (words: string) => void
  /** What can be done with the whole backlog. */
  children: ReactNode
}

function Choice<Value extends string>({ label, all, values, value, onChange }: {
  label: string; all: string; values: readonly Value[]; value: Value | null; onChange: (value: Value | null) => void
}) {
  return (
    <select className="cfab-backlog-select" aria-label={label} value={value ?? ''} onChange={(event) => onChange(values.find((each) => each === event.target.value) ?? null)}>
      <option value="">{all}</option>
      {values.map((each) => <option key={each} value={each}>{capital(each)}</option>)}
    </select>
  )
}

export function BacklogToolbar({ rows, filter, words, isNarrow, onFilterChange, onWordsChange, children }: BacklogToolbarProps) {
  const [isMoreOpen, setIsMoreOpen] = useState(false)
  const others = (
    <>
      <Choice label="Type" all="All types" values={TYPES} value={filter.type} onChange={(type) => onFilterChange({ ...filter, type })} />
      <Choice label="Impact" all="All impacts" values={IMPACTS} value={filter.impact} onChange={(impact) => onFilterChange({ ...filter, impact })} />
    </>
  )
  return (
    <div className="cfab-backlog-bar">
      <div className="cfab-segmented" role="group" aria-label="State">
        {stateChoices(rows).map(({ state, label, count }) => (
          <button
            key={state}
            type="button"
            aria-pressed={filter.state === state}
            className={cx('cfab-segmented__btn', filter.state === state && 'cfab-segmented__btn--active')}
            onClick={() => onFilterChange({ ...filter, state })}
          >
            {label} <span className="cfab-backlog-count">{count}</span>
          </button>
        ))}
      </div>
      <SearchField value={words} onChange={onWordsChange} placeholder="Search items" className="cfab-backlog-bar__search" />
      {isNarrow ? (
        <button
          type="button"
          className={cx('cfab-backlog-icon', (filter.type || filter.impact) && 'cfab-backlog-icon--on')}
          aria-label="More filters"
          title="More filters"
          aria-expanded={isMoreOpen}
          onClick={() => setIsMoreOpen(!isMoreOpen)}
        >
          <SlidersHorizontal size={14} aria-hidden="true" />
        </button>
      ) : others}
      {isNarrow ? isMoreOpen && others : <span className="cfab-backlog-bar__acts">{children}</span>}
    </div>
  )
}
