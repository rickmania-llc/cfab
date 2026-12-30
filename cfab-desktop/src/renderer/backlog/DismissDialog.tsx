import { useState } from 'react'
import { PlainDialog } from '../bots/PlainDialog'
import { DISMISS_REASONS, counted, dismissReason } from '../../shared/backlog/backlogText'
import type { BacklogActs } from './useBacklogActs'
import { useAsked } from './useAsked'

export interface DismissDialogProps {
  items: readonly { item: string; number: number; title: string }[]
  dismiss: BacklogActs['dismiss']
  note?: string
  onClose: () => void
}

export function DismissDialog({ items, dismiss, note, onClose }: DismissDialogProps) {
  const [chosen, setChosen] = useState<string>(DISMISS_REASONS[0])
  const [text, setText] = useState('')
  const { isPending, refused, ask } = useAsked(onClose)
  const reason = dismissReason(chosen, text)
  const [first] = items
  const isOne = items.length === 1

  return (
    <PlainDialog
      title={isOne ? `Dismiss item ${first.number}` : `Dismiss ${counted(items.length, 'item')}`}
      isPending={isPending}
      onClose={onClose}
      actions={
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--primary"
          disabled={isPending || reason === null}
          onClick={() => void (reason && ask(() => dismiss(items.map(({ item }) => item), reason)))}
        >
          Dismiss
        </button>
      }
    >
      <div className="cfab-backlog-form">
        {isOne
          ? <p>Item {first.number}, <strong>{first.title}</strong>, leaves the open list. It is not filed again when a run finds it, and you can reopen it.</p>
          : (
            <>
              <p>These leave the open list. They are not filed again when a run finds them, and you can reopen them.</p>
              <ul className="cfab-backlog-names">{items.map(({ item, number, title }) => <li key={item}><span className="cfab-backlog-mono">{number}</span> {title}</li>)}</ul>
            </>
          )}
        <fieldset className="cfab-backlog-form__choices">
          <legend className="cfab-backlog-hidden">Why</legend>
          {DISMISS_REASONS.map((each) => (
            <label key={each}><input type="radio" name="why" checked={chosen === each} onChange={() => setChosen(each)} /> {each}</label>
          ))}
        </fieldset>
        <label className="cfab-backlog-form__field">
          Why
          <textarea rows={3} value={text} onChange={(event) => setText(event.target.value)} />
        </label>
        {note && <p className="cfab-backlog-muted">{note}</p>}
        {refused && <div className="cfab-dialog__error" role="alert">{refused}</div>}
      </div>
    </PlainDialog>
  )
}
