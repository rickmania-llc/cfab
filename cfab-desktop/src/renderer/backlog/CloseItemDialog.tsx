import { useState } from 'react'
import { PlainDialog } from '../bots/PlainDialog'
import type { BacklogActs } from './useBacklogActs'
import { useAsked } from './useAsked'

export interface CloseItemDialogProps {
  item: { item: string; number: number; title: string }
  close: BacklogActs['close']
  onClose: () => void
}

export function CloseItemDialog({ item, close, onClose }: CloseItemDialogProps) {
  const [commit, setCommit] = useState('')
  const [note, setNote] = useState('')
  const { isPending, refused, ask } = useAsked(onClose)
  return (
    <PlainDialog
      title={`Item ${item.number} is fixed`}
      isPending={isPending}
      onClose={onClose}
      actions={
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--primary"
          disabled={isPending || !(commit.trim() || note.trim())}
          onClick={() => void ask(() => close([item.item], commit, note))}
        >
          Close as fixed
        </button>
      }
    >
      <div className="cfab-backlog-form">
        <p>{item.title}</p>
        <label className="cfab-backlog-form__field">
          The commit that fixed it, if you know it
          <input className="cfab-backlog-mono" value={commit} onChange={(event) => setCommit(event.target.value)} />
        </label>
        <label className="cfab-backlog-form__field">
          Note, needed when you do not know the commit
          <textarea rows={3} value={note} onChange={(event) => setNote(event.target.value)} />
        </label>
        {refused && <div className="cfab-dialog__error" role="alert">{refused}</div>}
      </div>
    </PlainDialog>
  )
}
