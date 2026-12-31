import { useEffect, useMemo, useRef, useState } from 'react'
import { FileDown, GitCompareArrows, History, ListChecks, Plus } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import { emptyResult, shownRows, sortAfter, standing, stillOnTheWay, withOnTheWay, without } from '../../shared/backlog/backlogRows'
import { dayText, NEEDS_NEWER, newDecisionsText, pairText, tabNotice } from '../../shared/backlog/backlogText'
import type { BacklogFilter } from '../../shared/backlog/backlogView'
import { proposalLine, sendersOf } from '../../shared/backlog/compareRows'
import { fillOffer, type FillOffer } from '../../shared/backlog/firstFill'
import { marksLeft } from '../../shared/backlog/marks'
import { dismissContent, selectionText } from '../../shared/backlog/several'
import { pairsOf, type Pair } from '../../shared/backlog/sameProblem'
import { isDamaged } from '../../shared/backlogShapes'
import { useSessions } from '../bots/botsStore'
import { openBot } from '../bots/openBot'
import { CardSkeleton, ConfirmDialog, EmptyState, type ContextMenuItem } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { AddItemDialog } from './AddItemDialog'
import { BacklogDecisions, type DecisionToShow } from './BacklogDecisions'
import { BacklogTable } from './BacklogTable'
import { BacklogToolbar } from './BacklogToolbar'
import { CloseItemDialog } from './CloseItemDialog'
import { CompareDialog } from './CompareDialog'
import { DismissDialog, type DismissDialogProps } from './DismissDialog'
import { EmptyBacklog } from './EmptyBacklog'
import { FillDialog } from './FillDialog'
import { MoreMenu } from './MoreMenu'
import { PlanItemsDialog } from './PlanItemsDialog'
import { ProposalPage } from './ProposalPage'
import { SelectionBar } from './SelectionBar'
import { WriteMarkdownDialog } from './WriteMarkdownDialog'
import { ItemPanel } from './ItemPanel'
import { SameProblemDialog } from './SameProblemDialog'
import { holdBacklog, useHeldBacklog } from './backlogStore'
import { usePastRuns, useBacklogList, useBacklogView, useProposals } from './useBacklog'
import { useBacklogActs } from './useBacklogActs'
import { useBacklogLaunch } from './useBacklogLaunch'
import { useKeptFocus } from './useKeptFocus'
import { useProposalBots } from './useProposals'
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
  | { kind: 'dismiss'; items: readonly Named[]; leftOut?: DismissDialogProps['leftOut'] }
  | { kind: 'close'; item: Named }
  | { kind: 'same'; pair: Pair }
  | { kind: 'plan'; items: readonly string[] }
  | { kind: 'write' }
  | { kind: 'compare' }
  | { kind: 'fill'; offer: FillOffer }
  | { kind: 'discard'; id: string }

/** Ages are counted in days, so that a page that stays open only has to look at the clock now and then. */
function useNow(): Date {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 10 * 60 * 1000)
    return () => window.clearInterval(timer)
  }, [])
  return now
}

export function BacklogTab({ project, root, item, onItemChange, proposal, onProposalChange, onOpenEntity }: BacklogTabProps) {
  const { read, data } = useBacklogList(project)
  const [view, setView] = useBacklogView(project)
  const { words, marks, onTheWay, said } = useHeldBacklog(project)
  const acts = useBacklogActs(project)
  const launch = useBacklogLaunch()
  const { read: proposalsRead, data: stored = [] } = useProposals(project)
  const { data: past } = usePastRuns(project)
  const sessions = useSessions()
  const { capabilities } = useCliCapabilities()
  const { start, sendAgain, discard, unsent } = useProposalBots(project, onProposalChange)
  // An unsent one would take away the button for the first fill, which gets the focus back when the launch is called off.
  const proposals = stored.filter(({ id }) => id !== unsent)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const kept = useKeptFocus<HTMLDivElement>()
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

  // A bot at work leaves nothing to decide yet.
  const toDecide = data && proposalsRead ? pairs.length + proposals.filter((each) => proposalLine(each, sessions)?.reader === null).length : null
  const decided = useRef<number | null>(null)
  useEffect(() => {
    const text = toDecide === null ? null : newDecisionsText(decided.current, toDecide)
    decided.current = toDecide
    if (text) holdBacklog(project, { said: text })
  }, [project, toDecide])

  const isOlder = capabilities?.['backlog counts']?.available === false
  const notice = isOlder ? NEEDS_NEWER : isNone ? null : tabNotice(read)
  if (notice === NEEDS_NEWER) return <div className="cfab-backlog"><EmptyState icon={ListChecks} message={NEEDS_NEWER} hint="The installed cfab has no backlog for the app yet." /></div>
  if (!data && !isNone) return <div className="cfab-backlog">{notice ? <EmptyState icon={ListChecks} message="The backlog cannot be read" hint={notice} /> : <CardSkeleton count={3} />}</div>

  if (proposal !== null) {
    return (
      <div {...kept} className="cfab-backlog" tabIndex={-1}>
        <ProposalPage
          key={proposal} project={project} root={root} id={proposal} rows={rows} now={now} discard={discard} onBack={() => onProposalChange(null)}
          onOpenItem={(name) => { onProposalChange(null); onItemChange(name) }}
        />
        <div className="cfab-backlog-hidden" role="status" aria-live="polite">{said}</div>
      </div>
    )
  }

  const setFilter = (filter: BacklogFilter): void => setView({ ...view, filter })
  const plan = (items: readonly string[]): void => setDialog({ kind: 'plan', items })
  const check = (items: readonly string[]): void => void launch({ kind: 'check', project, items })

  function closeItem(): void {
    const from = item
    onItemChange(null)
    // The row is wide again only after this, and then it can take the focus.
    window.requestAnimationFrame(() => kept.ref.current?.querySelector<HTMLElement>(`tr[data-item="${CSS.escape(from ?? '')}"]`)?.focus())
  }

  const addButton = (label: string) => <button type="button" className="cfab-backlog-btn" onClick={() => setDialog({ kind: 'add' })}><Plus size={13} aria-hidden="true" /> {label}</button>
  const compareButton = (
    <button type="button" className="cfab-backlog-btn" onClick={() => setDialog({ kind: 'compare' })}><GitCompareArrows size={13} aria-hidden="true" /> Compare a list</button>
  )
  const waiting = proposals.flatMap((each): DecisionToShow[] => {
    const line = proposalLine(each, sessions)
    if (!line) return []
    const { reader } = line
    const kind = !isDamaged(each) && each.kind === 'fill' ? 'fill' : 'compare'
    const act = (label: string, onClick: () => void) => <button key={label} type="button" className="cfab-backlog-btn" onClick={onClick}>{label}</button>
    return [{
      key: each.id, text: line.text,
      acts: line.acts.map((what) => {
        switch (what) {
          case 'open_bot': return act('Open the bot', () => { if (reader) openBot(reader) })
          case 'send_bot': return act('Send a bot', () => sendAgain(kind, each.id))
          case 'discard': return act('Discard', () => setDialog({ kind: 'discard', id: each.id }))
          default: return act('Look at it', () => onProposalChange(each.id))
        }
      })
    }]
  })
  const isFillWaiting = proposals.some((each) => !isDamaged(each) && each.kind === 'fill' && each.state !== 'settled')
  const offer = isFillWaiting ? null : fillOffer(past, root !== null)
  const more: ContextMenuItem[] = [
    ...(offer ? [{ label: offer.button, icon: History, disabled: offer.why !== null, tooltip: offer.why ?? undefined, action: () => setDialog({ kind: 'fill', offer }) }] : []),
    ...proposals.flatMap((each) => (isDamaged(each) || each.kind === 'fill' ? [] : [{
      label: `List from ${each.sender ?? ''}, ${dayText(each.created_at, now)}`, icon: GitCompareArrows, action: () => onProposalChange(each.id)
    }]))
  ]
  const decisions: DecisionToShow[] = pairs.map((pair) => ({
    key: `${pair[0].item} ${pair[1].item}`, text: pairText(pair),
    acts: <button type="button" className="cfab-backlog-btn" onClick={() => setDialog({ kind: 'same', pair })}>Compare the two</button>
  }))
  decisions.push(...waiting)
  const selection = selectionText(marks, shown)
  const writeButton = (
    <button type="button" className="cfab-backlog-icon" aria-label="Write as Markdown" title="Write as Markdown" onClick={() => setDialog({ kind: 'write' })}>
      <FileDown size={14} aria-hidden="true" />
    </button>
  )
  const isEmpty = standing(rows).length === 0
  const empty = shown.length === 0 ? emptyResult(rows, view.filter, words) : null

  return (
    <div {...kept} className={cx('cfab-backlog', item !== null && 'cfab-backlog--open')} tabIndex={-1}>
      <div className="cfab-backlog__list">
        {notice && <p className="cfab-backlog-notice" role="alert">{notice}</p>}
        {isEmpty ? (
          <>
            <BacklogDecisions decisions={decisions} />
            <EmptyBacklog offer={offer} onFill={() => { if (offer) setDialog({ kind: 'fill', offer }) }}>
              {addButton('Add one yourself')}
              {compareButton}
            </EmptyBacklog>
          </>
        ) : (
          <>
            <BacklogToolbar
              rows={rows} filter={view.filter} words={words} isNarrow={item !== null} onFilterChange={setFilter}
              onWordsChange={(next) => holdBacklog(project, { words: next })}
            >
              {compareButton}
              {addButton('Add')}
              {writeButton}
              <MoreMenu items={more} />
            </BacklogToolbar>
            {selection && (
              <SelectionBar
                text={selection} onPlan={() => plan(marks)} onCheck={() => check(marks)} onWrite={() => setDialog({ kind: 'write' })}
                onDismiss={() => {
                  const { toDismiss, leftOut } = dismissContent(rows, marks)
                  setDialog({ kind: 'dismiss', items: toDismiss, leftOut })
                }}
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
                onMark={(next) => holdBacklog(project, { marks: next, said: selectionText(next, shown) ?? 'Nothing is selected' })}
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
      {dialog?.kind === 'dismiss' && <DismissDialog items={dialog.items} leftOut={dialog.leftOut} dismiss={acts.dismiss} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'close' && <CloseItemDialog item={dialog.item} close={acts.close} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'plan' && (
        <PlanItemsDialog project={project} rows={rows} items={dialog.items} send={(action, client) => void launch(action, client)} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === 'compare' && <CompareDialog project={project} senders={sendersOf(rows, proposals)} start={start} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'fill' && <FillDialog project={project} offer={dialog.offer} start={start} onClose={() => setDialog(null)} />}
      <ConfirmDialog
        title="Discard it?" message="It is thrown away. No item of the backlog changes." confirmLabel="Discard" isOpen={dialog?.kind === 'discard'} isPending={false} onClose={() => setDialog(null)}
        onConfirm={() => {
          if (dialog?.kind === 'discard') void discard(dialog.id)
          setDialog(null)
        }}
      />
      {dialog?.kind === 'write' && <WriteMarkdownDialog project={project} rows={rows} shown={shown} marks={marks} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'same' && <SameProblemDialog pair={dialog.pair} now={now} acts={acts} onClose={() => setDialog(null)} />}
    </div>
  )
}
