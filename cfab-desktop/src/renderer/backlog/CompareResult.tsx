import { useState } from 'react'
import { SquareCheck, Square } from 'lucide-react'
import { counted, dayText } from '../../shared/backlog/backlogText'
import {
  answerQuestion, compareFilters, compareFoot, compareRow, decisionOf, filteredRows, readerOf, type CompareFilter, type CompareRow, type HereWords
} from '../../shared/backlog/compareRows'
import type { BacklogRow, Comparison } from '../../shared/backlogShapes'
import { useSessions } from '../bots/botsStore'
import { ConfirmDialog, toast, toastCliError } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { openSourceCitation } from '../workbench/openEntity'
import { DismissDialog } from './DismissDialog'
import { ProposalFrame } from './ProposalFrame'
import { SameAsDialog } from './SameAsDialog'
import { callCli } from './useBacklogActs'
import { useProposalWrites } from './useProposals'

export interface CompareResultProps {
  project: string
  root: string | null
  proposal: Comparison
  rows: readonly BacklogRow[]
  now: Date
  readAgain: () => void
  onBack: () => void
  onOpenItem: (item: string) => void
  discard: () => Promise<boolean>
}

type Asked = { kind: 'same'; row: CompareRow } | { kind: 'dismiss'; row: CompareRow } | { kind: 'answer'; question: string }

export function CompareResult({ project, root, proposal, rows: items, now, readAgain, onBack, onOpenItem, discard }: CompareResultProps) {
  const [filter, setFilter] = useState<CompareFilter>('all')
  const [open, setOpen] = useState<readonly number[]>([])
  const [asked, setAsked] = useState<Asked | null>(null)
  const { sent, isPending, refused, choose, acceptAll } = useProposalWrites(project, proposal, readAgain)
  const isBeingRead = readerOf(proposal, useSessions()) !== null
  // A choice that is on its way stands in its row already.
  const entries = proposal.entries.map((entry) => {
    const given = sent[String(entry.entry)]
    return given ? { ...entry, decision: given.do === null ? null : { do: given.do, impact: given.impact ?? null, item: given.item ?? null, reason: given.reason ?? null } } : entry
  })
  const rows = entries.map((entry) => compareRow(entry, isBeingRead))
  const foot = compareFoot({ entries })
  const sender = proposal.sender ?? ''
  const file = proposal.source.name

  function handleChoice(row: CompareRow, value: string): void {
    const offer = row.choices.find((choice) => choice.value === value)?.offer ?? null
    if (offer?.do === 'same_as' && !offer.item) setAsked({ kind: 'same', row })
    else if (offer?.do === 'dismiss') setAsked({ kind: 'dismiss', row })
    else choose([decisionOf(row.entry, offer)])
  }

  async function saveAnswer(): Promise<void> {
    setAsked(null)
    const name = sender.replace(/[^\p{L}\p{N}-]+/gu, '-')
    const out = await window.cfab.cli.pickSaveFile({ title: `Save the answer for ${sender}`, defaultPath: `answer-for-${name}.md`, filters: [{ name: 'Markdown', extensions: ['md'] }] })
    if (!out) return
    const result = await callCli('backlogAnswer', { project, proposal: proposal.id, out })
    if (result.ok) toast({ message: `The answer for ${sender} is in ${out}`, variant: 'success' })
    else toastCliError(result)
  }

  const itemLine = ({ item, number, title, state, place }: HereWords) => (
    <div key={item}>
      <button type="button" className="cfab-backlog-link" onClick={() => onOpenItem(item)}><span className="cfab-backlog-mono">{number}</span> {title}</button>
      <div className="cfab-backlog-muted">
        {state}
        {place && <>, {root ? (
          <button type="button" className="cfab-backlog-link cfab-backlog-mono" onClick={() => openSourceCitation(project, root, place.path, place.line ?? undefined)}>{place.text}</button>
        ) : <span className="cfab-backlog-mono">{place.text}</span>}</>}
      </div>
    </div>
  )

  return (
    <ProposalFrame
      project={project}
      title={`List from ${sender}`}
      text={`${file ? `${file}, ` : ''}${counted(rows.length, 'entry', 'entries')}, compared ${dayText(proposal.created_at, now)} at ${new Date(proposal.created_at).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`}
      refused={refused}
      isDiscardInMenu
      discardText={`The comparison with the list from ${sender} is thrown away. What was accepted already stays in the backlog.`}
      onBack={onBack}
      discard={discard}
      foot={<>{foot.toChoose && <strong>{foot.toChoose}</strong>} {foot.text}</>}
      acts={
        <>
          <button
            type="button"
            className="cfab-backlog-btn"
            onClick={() => {
              const question = answerQuestion(proposal)
              if (question) setAsked({ kind: 'answer', question })
              else void saveAnswer()
            }}
          >
            Save the answer for {sender}…
          </button>
          <button type="button" className="cfab-backlog-btn cfab-backlog-btn--main" disabled={isPending || !foot.canAccept} onClick={() => void acceptAll(`Accepted: ${foot.text}`)}>{foot.button}</button>
        </>
      }
    >
      <div className="cfab-segmented" role="group" aria-label="Entries">
        {compareFilters(rows).map(({ filter: each, label, count }) => (
          <button key={each} type="button" aria-pressed={filter === each} className={cx('cfab-segmented__btn', filter === each && 'cfab-segmented__btn--active')} onClick={() => setFilter(each)}>
            {label} <span className="cfab-backlog-count">{count}</span>
          </button>
        ))}
      </div>
      <table className="cfab-backlog-plain">
        <thead><tr><th>Their list</th><th className="cfab-backlog-plain__what">What it is</th><th>Your backlog</th><th className="cfab-backlog-plain__choice">What to do</th></tr></thead>
        <tbody>
          {filteredRows(rows, filter).map((row) => {
            const isOpen = open.includes(row.entry)
            const Box = row.isTicked ? SquareCheck : Square
            return (
                <tr key={row.entry} className={cx(row.isToChoose && 'cfab-backlog-plain__row--choose')}>
                  <td>
                    <div className="cfab-backlog-theirs">
                      <Box size={14} className={cx(row.isTicked && 'cfab-backlog-theirs__ticked')} aria-hidden="true" />
                      <div>
                        <button type="button" className="cfab-backlog-link cfab-backlog-link--plain" aria-expanded={isOpen} title={row.text} onClick={() => setOpen(isOpen ? open.filter((each) => each !== row.entry) : [...open, row.entry])}>{row.title}</button>
                        <div className="cfab-backlog-muted">{row.theirs}</div>
                      </div>
                    </div>
                    {isOpen && <pre className="cfab-backlog-words">{row.text}</pre>}
                  </td>
                  <td><span className={cx('cfab-backlog-pill', `cfab-backlog-pill--${row.row.replaceAll('_', '-')}`)}>{row.label}</span></td>
                  <td>
                    {row.here.map(itemLine)}
                    {row.notHere && <div className="cfab-backlog-muted">{row.notHere}</div>}
                    {row.why && <div className="cfab-backlog-muted">{row.why}</div>}
                  </td>
                  <td>
                    {row.said ?? (
                      <select className="cfab-backlog-select" aria-label={`What to do with: ${row.title}`} aria-busy={isPending} value={row.value} onChange={(event) => handleChoice(row, event.target.value)}>
                        {(row.isToChoose || row.canTakeBack) && <option value="" disabled={!row.canTakeBack}>Choose…</option>}
                        {row.choices.map(({ value, text }) => <option key={value} value={value}>{text}</option>)}
                      </select>
                    )}
                    {row.remark && <div className="cfab-backlog-notice">{row.remark}</div>}
                  </td>
                </tr>
            )
          })}
        </tbody>
      </table>
      {proposal.other_lines.length > 0 && (
        <details className="cfab-backlog-other">
          <summary>Other lines of the list, in no entry</summary>
          {proposal.other_lines.map(({ text }, index) => <pre key={index} className="cfab-backlog-words">{text}</pre>)}
        </details>
      )}
      {asked?.kind === 'same' && (
        <SameAsDialog
          title={asked.row.title} rows={items} onClose={() => setAsked(null)}
          onChoose={(item) => choose([{ entry: asked.row.entry, do: 'same_as', item }])}
        />
      )}
      {asked?.kind === 'dismiss' && asked.row.here[0] && (
        <DismissDialog
          items={[{ item: asked.row.here[0].item, number: Number(asked.row.here[0].number), title: asked.row.here[0].title }]}
          note="It is dismissed when you accept."
          dismiss={async (_items, reason) => {
            choose([{ entry: asked.row.entry, do: 'dismiss', reason }])
            return null
          }}
          onClose={() => setAsked(null)}
        />
      )}
      <ConfirmDialog
        title="Save the answer now?" message={asked?.kind === 'answer' ? asked.question : ''} confirmLabel="Save it anyway" variant="default" isOpen={asked?.kind === 'answer'}
        isPending={false} onConfirm={() => void saveAnswer()} onClose={() => setAsked(null)}
      />
    </ProposalFrame>
  )
}
