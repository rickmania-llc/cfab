// QuickOpen -- Ctrl+P fuzzy file finder over the project the code navigator shows: the working tree's tracked and
// untracked files, or the tree of the branch being browsed or compared. Mounted by the navigator, so the shortcut
// only exists in the Code section; a terminal keeps Ctrl+P for its shell, and an open modal keeps the keyboard.
import { useDeferredValue, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { FileSearch } from 'lucide-react'
import { fuzzyFilter, type FuzzyMatch } from './fuzzy'
import { useGitQuery } from './hooks/useGit'
import '../ambient/ambient.css'
import './code.css'

const MAX_RESULTS = 100

export interface QuickOpenProps {
  projectId: string
  root: string
  /** The branch whose files to search; the working tree when omitted. */
  listingRef?: string
  onOpen: (relPath: string, toSide: boolean) => void
}

function isQuickOpenShortcut(event: KeyboardEvent): boolean {
  return (event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'p'
}

function highlight(text: string, offset: number, positions: ReadonlySet<number>): ReactNode[] {
  return [...text].map((char, index) =>
    positions.has(offset + index) ? (
      <mark key={index} className="cfab-quick-open__hit">
        {char}
      </mark>
    ) : (
      char
    )
  )
}

function ResultRow({ match, active, onPick }: { match: FuzzyMatch; active: boolean; onPick: (toSide: boolean) => void }) {
  const slash = match.path.lastIndexOf('/')
  const positions = new Set(match.positions)
  return (
    <div
      role="option"
      aria-selected={active}
      data-active={active || undefined}
      className={'cfab-palette-row' + (active ? ' cfab-palette-row--active' : '')}
      onMouseDown={(event) => {
        event.preventDefault()
        onPick(event.ctrlKey || event.metaKey)
      }}
    >
      <span className="cfab-palette-row__label">{highlight(match.path.slice(slash + 1), slash + 1, positions)}</span>
      {slash > 0 && <span className="cfab-palette-row__breadcrumb">{highlight(match.path.slice(0, slash), 0, positions)}</span>}
    </div>
  )
}

export function QuickOpen({ projectId, root, listingRef, onOpen }: QuickOpenProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const deferredQuery = useDeferredValue(query)
  const listRef = useRef<HTMLDivElement | null>(null)
  const files = useGitQuery(['git', projectId, 'files', root, listingRef ?? ''], () => window.cfab.git.listFiles(root, listingRef), open)
  const matches = useMemo(
    () => (files.data?.ok ? fuzzyFilter(deferredQuery, files.data.files, MAX_RESULTS) : []),
    [files.data, deferredQuery]
  )

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent): void {
      if (!isQuickOpenShortcut(event)) return
      if (event.target instanceof Element && event.target.closest('.xterm')) return
      if (document.querySelector('[aria-modal="true"]')) return
      event.preventDefault()
      event.stopPropagation()
      setQuery('')
      setActive(0)
      setOpen(true)
    }
    window.addEventListener('keydown', handleKeyDown, true)
    return () => window.removeEventListener('keydown', handleKeyDown, true)
  }, [])

  useEffect(() => {
    listRef.current?.querySelector('[data-active]')?.scrollIntoView({ block: 'nearest' })
  }, [active, matches])

  if (!open) return null

  // Typing deferred the list; Enter right after a keystroke must act on what was typed, not the list still showing.
  function pick(index: number, toSide: boolean): void {
    const current = deferredQuery === query || !files.data?.ok ? matches : fuzzyFilter(query, files.data.files, MAX_RESULTS)
    const match = current[index]
    if (!match) return
    setOpen(false)
    onOpen(match.path, toSide)
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLInputElement>): void {
    if (event.key === 'Escape') {
      event.preventDefault()
      setOpen(false)
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((index) => Math.min(index + 1, Math.max(matches.length - 1, 0)))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((index) => Math.max(index - 1, 0))
    } else if (event.key === 'Enter') {
      event.preventDefault()
      pick(active, event.ctrlKey || event.metaKey)
    }
  }

  const total = files.data?.ok ? files.data.files.length : 0
  let hint: string | null = null
  if (!files.data) hint = 'Listing files…'
  else if (!files.data.ok) hint = `Could not list files (${files.data.error ?? 'error'})`
  else if (matches.length === 0) hint = `No files match "${query}"`

  return createPortal(
    <div className="cfab-palette-overlay" onMouseDown={() => setOpen(false)}>
      <div
        className="cfab-palette cfab-quick-open"
        role="dialog"
        aria-modal="true"
        aria-label="Go to file"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="cfab-palette__search">
          <FileSearch size={14} aria-hidden="true" />
          <input
            autoFocus
            type="text"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value)
              setActive(0)
            }}
            onKeyDown={handleKeyDown}
            placeholder={total ? `Go to file — ${total.toLocaleString()} files${files.data?.truncated ? '+' : ''}` : 'Go to file'}
            aria-label="Go to file"
            role="combobox"
            aria-expanded
            aria-controls="quick-open-list"
            className="cfab-palette__input"
          />
        </div>
        <div id="quick-open-list" ref={listRef} role="listbox" className="cfab-palette__body">
          {hint ? (
            <div className="cfab-palette-group__hint">{hint}</div>
          ) : (
            matches.map((match, index) => (
              <ResultRow key={match.path} match={match} active={index === active} onPick={(toSide) => pick(index, toSide)} />
            ))
          )}
        </div>
      </div>
    </div>,
    document.body
  )
}

export default QuickOpen
