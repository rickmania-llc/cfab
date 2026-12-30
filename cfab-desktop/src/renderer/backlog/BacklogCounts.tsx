import type { MouseEvent } from 'react'
import { ListChecks } from 'lucide-react'
import { cx } from '../components/shared/classNames'
import type { ProjectCounts } from '../../shared/backlogShapes'
import { cardWords, decisionDot, rowNumber } from '../../shared/backlog/backlogText'
import { ImpactPill } from './BacklogPills'
import './backlog.css'

function Dot({ counts }: { counts: ProjectCounts | undefined }) {
  const text = decisionDot(counts)
  return text && <span className="cfab-backlog-dot" role="img" aria-label={text} title={text} />
}

/** The backlog on a project's card. A click opens it. */
export function CardBacklog({ counts, name, onOpen }: { counts: ProjectCounts | undefined; name: string; onOpen: () => void }) {
  const { text, pills, tooltip } = cardWords(counts)
  if (!counts) return null
  if (text === null) return <span className="cfab-backlog-card cfab-backlog-muted" title={tooltip ?? undefined}><ListChecks size={13} aria-label={tooltip ?? undefined} /></span>
  return (
    <button
      type="button"
      className="cfab-backlog-card"
      aria-label={`Open the backlog of ${name}: ${[text, ...pills.map((pill) => pill.text), decisionDot(counts)].filter(Boolean).join(', ')}`}
      onClick={(event: MouseEvent) => {
        event.stopPropagation()
        onOpen()
      }}
      onKeyDown={(event) => event.stopPropagation()}
    >
      <ListChecks size={13} aria-hidden="true" />
      <span>{text}</span>
      {pills.map((pill) => <ImpactPill key={pill.impact} impact={pill.impact} text={pill.text} />)}
      <Dot counts={counts} />
    </button>
  )
}

/** The number of open items at a project's name. */
export function RowBacklog({ counts }: { counts: ProjectCounts | undefined }) {
  const number = rowNumber(counts)
  return (
    <>
      <Dot counts={counts} />
      {number && <span className={cx('cfab-backlog-number', number.isBad && 'cfab-backlog-number--bad')} role="img" aria-label={number.label} title={number.label}>{number.count}</span>}
    </>
  )
}
