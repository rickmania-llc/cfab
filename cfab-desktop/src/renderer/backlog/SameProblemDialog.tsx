import { PlainDialog } from '../bots/PlainDialog'
import { placeText } from '../../shared/backlog/backlogRows'
import { filedText } from '../../shared/backlog/backlogText'
import { joinOf, whyNotOne, type Pair } from '../../shared/backlog/sameProblem'
import { ImpactPill } from './BacklogPills'
import type { BacklogActs } from './useBacklogActs'
import { useAsked } from './useAsked'

export interface SameProblemDialogProps {
  pair: Pair
  now: Date
  acts: Pick<BacklogActs, 'join' | 'different'>
  onClose: () => void
}

export function SameProblemDialog({ pair, now, acts, onClose }: SameProblemDialogProps) {
  const { isPending, refused, ask } = useAsked(onClose)
  const reason = whyNotOne(pair)
  return (
    <PlainDialog
      title="Are these the same problem?"
      className="cfab-backlog-wide"
      cancelLabel="Decide later"
      isPending={isPending}
      onClose={onClose}
      actions={
        <>
          <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" disabled={isPending} onClick={() => void ask(() => acts.different(pair))}>They are different</button>
          <button
            type="button"
            className="cfab-dialog__btn cfab-dialog__btn--primary"
            disabled={isPending || reason !== null}
            aria-describedby="cfab-backlog-one"
            onClick={() => void ask(() => acts.join(pair))}
          >
            Make them one
          </button>
        </>
      }
    >
      <div className="cfab-backlog-pair">
        {pair.map((row) => (
          <article key={row.item} className="cfab-backlog-pair__card" aria-label={`Item ${row.number}`}>
            <div className="cfab-backlog-pair__head"><span className="cfab-backlog-mono">{row.number}</span><ImpactPill impact={row.impact} /></div>
            <h3>{row.title}</h3>
            <p className="cfab-backlog-text">{row.description}</p>
            {row.place?.path && <p className="cfab-backlog-mono">{placeText(row.place)}</p>}
            <p className="cfab-backlog-muted">{filedText(row, now)}</p>
          </article>
        ))}
      </div>
      <p id="cfab-backlog-one" className="cfab-backlog-muted">
        {reason ?? `Making them one keeps number ${joinOf(pair).stays} and the sightings of both. You can take them apart again later.`}
      </p>
      {refused && <div className="cfab-dialog__error" role="alert">{refused}</div>}
    </PlainDialog>
  )
}
