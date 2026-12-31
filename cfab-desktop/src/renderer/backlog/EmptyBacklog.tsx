import type { ReactNode } from 'react'
import { ListChecks } from 'lucide-react'
import type { FillOffer } from '../../shared/backlog/firstFill'
import { EmptyState } from '../components/shared'

/** A backlog that never had an item, with what past runs could fill it with. */
export function EmptyBacklog({ offer, onFill, children }: { offer: FillOffer | null; onFill: () => void; children: ReactNode }) {
  return (
    <EmptyState
      icon={ListChecks}
      message="No items yet"
      hint={offer ? `${offer.text} A bot can go through them, check each one in the code of today, and show you what is left. Nothing is kept until you say so.` : undefined}
      action={
        <>
          <span className="cfab-backlog-empty__acts">
            {offer && <button type="button" className="cfab-backlog-btn cfab-backlog-btn--main" disabled={offer.why !== null} onClick={onFill}>{offer.button}</button>}
            {children}
          </span>
          {offer?.why && <p className="cfab-backlog-muted">{offer.why}</p>}
        </>
      }
    />
  )
}
