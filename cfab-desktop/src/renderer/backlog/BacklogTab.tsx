import { useEffect, useMemo, useRef, useState } from 'react'
import { FileDown, ListChecks, Plus } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import { emptyResult, shownRows, sortAfter, standing, stillOnTheWay, withOnTheWay, without } from '../../shared/backlog/backlogRows'
import { NEEDS_NEWER, pairText, tabNotice } from '../../shared/backlog/backlogText'
import type { BacklogFilter } from '../../shared/backlog/backlogView'
import { marksLeft } from '../../shared/backlog/marks'
import { selectionText } from '../../shared/backlog/several'
import { pairsOf, type Pair } from '../../shared/backlog/sameProblem'
import { CardSkeleton, EmptyState } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { AddItemDialog } from './AddItemDialog'
import { BacklogDecisions, type DecisionToShow } from './BacklogDecisions'
import { BacklogTable } from './BacklogTable'
import { BacklogToolbar } from './BacklogToolbar'
import { CloseItemDialog } from './CloseItemDialog'
import { DismissDialog } from './DismissDialog'
import { EmptyBacklog } from './EmptyBacklog'
import { PlanItemsDialog } from './PlanItemsDialog'
import { SelectionBar } from './SelectionBar'
import { WriteMarkdownDialog } from './WriteMarkdownDialog'
import { ItemPanel } from './ItemPanel'
import { SameProblemDialog } from './SameProblemDialog'
import { holdBacklog, useHeldBacklog } from './backlogStore'
import { useBacklogList, useBacklogView } from './useBacklog'
import { useBacklogActs } from './useBacklogActs'
import { useBacklogLaunch } from './useBacklogLaunch'
import './backlog.css'

export interface BacklogTabProps {
  project: string
  /** Where the project's code is on this computer; null when it is not here. */
  root: string | null
  item: string | null
  onItemChange: (item: string | null) => void
  proposal: string | null
  onProposalChange: (proposal: string | null) => void
  onOpenEntity: (ref: EntityRef) => void
}

interface Named { item: string; number: number; title: string }

type Dialog =
  | { kind: 'add' }
  | { kind: 'dismiss'; items: readonly Named[] }
  | { kind: 'close'; item: Named }
  | { kind: 'same'; pair: Pair }
  | { kind: 'plan'; items: readonly string[] }
  | { kind: 'write' }

/** Ages are counted in days, so that a page that stays open only has to look at the clock now and then. */
function useNow(): Date {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 10 * 60 * 1000)
    return () => window.clearInterval(timer)
  }, [])
  return now
}

export function BacklogTab({ project, root, item, onItemChange, onOpenEntity }: BacklogTabProps) {
  const { read, data } = useBacklogList(project)
  const [view, setView] = useBacklogView(project)
  const { words, marks, onTheWay, said } = useHeldBacklog(project)
  const acts = useBacklogActs(project)
  const launch = useBacklogLaunch()
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const page = useRef<HTMLDivElement>(null)
  const now = useNow()

  useEffect(() => {
    if (!data) return
    const left = marksLeft(marks, data)
    const waiting = stillOnTheWay(data, onTheWay)
    if (left !== marks || waiting !== onTheWay) holdBacklog(project, { marks: left, onTheWay: waiting })
  }, [project, data, marks, onTheWay])

  // A project that never had a backlog has no file, which is no fault.
  const isNone = read?.state === 'not_found'
  const rows = useMemo(() => withOnTheWay(data ?? [], onTheWay), [data, onTheWay])
  const shown = useMemo(() => shownRows(rows, view, words), [rows, view, words])
  const pairs = useMemo(() => pairsOf(rows), [rows])

  const notice = isNone ? null : tabNotice(read)
  if (notice === NEEDS_NEWER) return <div className="cfab-backlog"><EmptyState icon={ListChecks} message={NEEDS_NEWER} hint="The installed cfab has no backlog for the app yet." /></div>
  if (!data && !isNone) return <div className="cfab-backlog">{notice ? <EmptyState icon={ListChecks} message="The backlog cannot be read" hint={notice} /> : <CardSkeleton count={3} />}</div>

  const setFilter = (filter: BacklogFilter): void => setView({ ...view, filter })
  const plan = (items: readonly string[]): void => setDialog({ kind: 'plan', items })
  const check = (items: readonly string[]): void => void launch({ kind: 'check', project, items })

  function closeItem(): void {
    const from = item
    onItemChange(null)
    // The row is wide again only after this, and then it can take the focus.
    window.requestAnimationFrame(() => page.current?.querySelector<HTMLElement>(`tr[data-item="${CSS.escape(from ?? '')}"]`)?.focus())
  }

  const addButton = <button type="button" className="cfab-backlog-btn" onClick={() => setDialog({ kind: 'add' })}><Plus size={13} aria-hidden="true" /> Add</button>
  const decisions: DecisionToShow[] = pairs.map((pair) => ({
    key: `${pair[0].item} ${pair[1].item}`, text: pairText(pair),
    acts: <button type="button" className="cfab-backlog-btn" onClick={() => setDialog({ kind: 'same', pair })}>Compare the two</button>
  }))
  const selection = selectionText(marks, shown)
  const writeButton = (
    <button type="button" className="cfab-backlog-icon" aria-label="Write as Markdown" title="Write as Markdown" onClick={() => setDialog({ kind: 'write' })}>
      <FileDown size={14} aria-hidden="true" />
    </button>
  )
  const isEmpty = standing(rows).length === 0
  const empty = shown.length === 0 ? emptyResult(rows, view.filter, words) : null

  return (
    <div ref={page} className={cx('cfab-backlog', item !== null && 'cfab-backlog--open')}>
      <div className="cfab-backlog__list">
        {notice && <p className="cfab-backlog-notice" role="alert">{notice}</p>}
        {isEmpty ? (
          <EmptyBacklog>{addButton}</EmptyBacklog>
        ) : (
          <>
            <BacklogToolbar
              rows={rows} filter={view.filter} words={words} isNarrow={item !== null} onFilterChange={setFilter}
              onWordsChange={(next) => holdBacklog(project, { words: next })}
            >
              {addButton}
              {writeButton}
            </BacklogToolbar>
            {selection && (
              <SelectionBar
                text={selection} onPlan={() => plan(marks)} onCheck={() => check(marks)} onWrite={() => setDialog({ kind: 'write' })}
                onDismiss={() => setDialog({ kind: 'dismiss', items: rows.filter((row) => marks.includes(row.item)) })}
                onClear={() => holdBacklog(project, { marks: [] })}
              />
            )}
            <BacklogDecisions decisions={decisions} />
            {empty ? (
              <EmptyState
                message={empty.text}
                action={
                  <button
                    type="button"
                    className="cfab-backlog-btn"
                    onClick={() => {
                      setFilter(without(view.filter, empty.takeOff))
                      if (empty.takeOff.includes('words')) holdBacklog(project, { words: '' })
                    }}
                  >
                    Take off
                  </button>
                }
              />
            ) : (
              <BacklogTable
                rows={shown} pairs={pairs} sort={view.sort} marks={marks} openItem={item} isNarrow={item !== null} now={now}
                onSort={(column) => setView({ ...view, sort: sortAfter(view.sort, column) })}
                onMark={(next) => holdBacklog(project, { marks: next })}
                onOpen={onItemChange}
              />
            )}
          </>
        )}
      </div>

      {item !== null && (
        <ItemPanel
          project={project} root={root} name={item} shown={shown.map((row) => row.item)} onTheWay={onTheWay} width={view.widths.panel} now={now} acts={acts}
          onWidthChange={(panel) => setView({ ...view, widths: { panel } })}
          onGoTo={onItemChange} onClose={closeItem} onPlan={plan} onCheck={check} onOpenEntity={onOpenEntity}
          onDismiss={(from) => setDialog({ kind: 'dismiss', items: [from] })}
          onFixed={(from) => setDialog({ kind: 'close', item: from })}
        />
      )}

      <div className="cfab-backlog-hidden" role="status" aria-live="polite">{said}</div>
      {dialog?.kind === 'add' && <AddItemDialog project={project} onOpen={onItemChange} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'dismiss' && <DismissDialog items={dialog.items} dismiss={acts.dismiss} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'close' && <CloseItemDialog item={dialog.item} close={acts.close} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'plan' && (
        <PlanItemsDialog project={project} rows={rows} items={dialog.items} send={(action, client) => void launch(action, client)} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === 'write' && <WriteMarkdownDialog project={project} rows={rows} shown={shown} marks={marks} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'same' && <SameProblemDialog pair={dialog.pair} now={now} acts={acts} onClose={() => setDialog(null)} />}
    </div>
  )
}
