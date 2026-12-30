import { useState, type ReactNode } from 'react'
import { Copy } from 'lucide-react'
import { decisionLine } from '../../shared/backlog/backlogText'

export interface DecisionToShow {
  key: string
  text: string
  acts: ReactNode
}

/** The line above the table that says what waits for the user, one at a time. */
export function BacklogDecisions({ decisions }: { decisions: readonly DecisionToShow[] }) {
  const [at, setAt] = useState(0)
  const line = decisionLine(decisions.map(({ text }) => text), at)
  if (!line) return null
  return (
    <div className="cfab-backlog-decision" role="status">
      <Copy size={14} aria-hidden="true" />
      <span className="cfab-backlog-decision__text"><strong>{line.lead}</strong> {line.text}</span>
      {decisions[at % decisions.length].acts}
      {decisions.length > 1 && <button type="button" className="cfab-backlog-btn" onClick={() => setAt((at + 1) % decisions.length)}>Next</button>}
    </div>
  )
}
