import { useState } from 'react'
import type { AgentClient } from '../../shared/agentLaunch'
import type { BacklogAction } from '../../shared/backlog/backlogActions'
import { counted } from '../../shared/backlog/backlogText'
import { epicChoices, planAction, planContent } from '../../shared/backlog/several'
import type { BacklogRow } from '../../shared/backlogShapes'
import { PlainDialog } from '../bots/PlainDialog'
import { useEpics } from '../planning/hooks/usePlanning'
import { ImpactPill } from './BacklogPills'
import { BotChoice } from './BotChoice'
import { useBacklogChanges } from './useBacklog'
import { useClients } from './useClients'

export interface PlanItemsDialogProps {
  project: string
  rows: readonly BacklogRow[]
  items: readonly string[]
  /** Starts the bot. Nothing is planned by it: the planner links the items when it writes the feature. */
  send: (action: BacklogAction, client: AgentClient | undefined) => void
  onClose: () => void
}

export function PlanItemsDialog({ project, rows, items, send, onClose }: PlanItemsDialogProps) {
  const { data: changes } = useBacklogChanges(project, items)
  const { data: epics } = useEpics()
  const clients = useClients()
  const [epic, setEpic] = useState('')
  const [as, setAs] = useState<'one' | 'groups'>('one')
  const [client, setClient] = useState<AgentClient>()
  const content = planContent(rows, items, changes)
  const action = planAction(project, content, epic, as)
  const count = content.toPlan.length

  return (
    <PlainDialog
      title={`Plan ${counted(count, 'item')}`}
      className="cfab-backlog-wide"
      onClose={onClose}
      actions={
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--primary"
          disabled={action === null}
          onClick={() => {
            onClose()
            // The launch dialog gives the focus back to whatever has it now, so this one gives it back first.
            if (action) setTimeout(() => send(action, client ?? clients[0]), 0)
          }}
        >
          Send the planner
        </button>
      }
    >
      <div className="cfab-backlog-form">
        <ul className="cfab-backlog-names">
          {content.toPlan.map(({ row, notice }) => (
            <li key={row.item}>
              <span className="cfab-backlog-mono">{row.number}</span><span className="cfab-backlog-names__title">{row.title}</span>
              {notice && <span className="cfab-backlog-notice">{notice}</span>}
              <ImpactPill impact={row.impact} />
            </li>
          ))}
        </ul>
        {content.leftOut.length > 0 && (
          <>
            <p className="cfab-backlog-muted">Left out:</p>
            <ul className="cfab-backlog-names">
              {content.leftOut.map(({ row, why }) => (
                <li key={row.item}><span className="cfab-backlog-mono">{row.number}</span><span className="cfab-backlog-names__title">{row.title}</span><span className="cfab-backlog-muted">{why}</span></li>
              ))}
            </ul>
          </>
        )}
        {changes && !changes.checkable && changes.reason && <p className="cfab-backlog-notice">{changes.reason}</p>}
        <p className="cfab-backlog-muted">Items whose file changed since the last check are checked first. What is gone is closed and left out.</p>
        {count > 1 && (
          <fieldset className="cfab-backlog-form__choices">
            <legend className="cfab-backlog-hidden">How they are planned</legend>
            <label><input type="radio" name="as" checked={as === 'one'} onChange={() => setAs('one')} /> One feature with all of them<small>The planner says so if it is too much for one.</small></label>
            <label><input type="radio" name="as" checked={as === 'groups'} onChange={() => setAs('groups')} /> Let the planner propose groups<small>You agree to the groups before anything is written.</small></label>
          </fieldset>
        )}
        <label className="cfab-backlog-form__field">
          Epic
          <select value={epic} onChange={(event) => setEpic(event.target.value)}>
            {epicChoices(epics?.epics ?? []).map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <BotChoice job="Planner" clients={clients} value={client} onChange={setClient} />
      </div>
    </PlainDialog>
  )
}
