import { useState } from 'react'
import { shownRows } from '../../shared/backlog/backlogRows'
import type { BacklogRow } from '../../shared/backlogShapes'
import { PlainDialog } from '../bots/PlainDialog'
import { SearchField } from '../components/shared'
import { StatePill } from './BacklogPills'

const MOST = 50

/** Finds the item that an entry of a list is the same as. */
export function SameAsDialog({ title, rows, onChoose, onClose }: { title: string; rows: readonly BacklogRow[]; onChoose: (item: string) => void; onClose: () => void }) {
  const [words, setWords] = useState('')
  const [chosen, setChosen] = useState<string | null>(null)
  const found = shownRows(rows, { filter: { state: 'all', type: null, impact: null }, sort: null }, words)
  const shown = found.slice(0, MOST)
  const isShown = shown.some(({ item }) => item === chosen)
  return (
    <PlainDialog
      title="The same as…"
      className="cfab-backlog-wide"
      onClose={onClose}
      actions={
        <button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={!isShown} onClick={() => { onClose(); if (chosen) onChoose(chosen) }}>The same</button>
      }
    >
      <div className="cfab-backlog-form">
        <p>{title}</p>
        <SearchField value={words} onChange={setWords} placeholder="Search items" />
        <fieldset className="cfab-backlog-form__choices cfab-backlog-find">
          <legend className="cfab-backlog-hidden">Item</legend>
          {shown.map((row) => (
            <label key={row.item}>
              <input type="radio" name="item" checked={chosen === row.item} onChange={() => setChosen(row.item)} /> <span className="cfab-backlog-mono">{row.number}</span> {row.title} <StatePill state={row.state} />
            </label>
          ))}
        </fieldset>
        {shown.length === 0 && <p className="cfab-backlog-muted">No item has these words.</p>}
        {found.length > MOST && <p className="cfab-backlog-muted">{found.length - MOST} more. Search for them.</p>}
      </div>
    </PlainDialog>
  )
}
