import { ArrowRight, FileText } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import type { LaunchOptions } from '../../shared/bots/sendBot'
import { BotFace } from './BotFace'

/** The bot that hands over, what it hands over, and the bot that gets it. */
export function HandOverPicture({ options: { job, handedOver }, old }: { options: LaunchOptions; old?: SessionInfo }) {
  return (
    <div className="cfab-hand-over">
      {old && (
        <>
          <figure>
            <BotFace job={old.job} look={old.look} need={old.need} size={64} />
            <figcaption>{old.job === job ? old.name : handedOver.did}</figcaption>
          </figure>
          <span className="cfab-hand-over__line" aria-hidden="true" />
        </>
      )}
      <span className="cfab-hand-over__document"><FileText size={14} aria-hidden="true" /> {handedOver.document}</span>
      <ArrowRight size={18} aria-hidden="true" />
      <figure>
        <BotFace job={job} look="resting" size={64} />
        <figcaption>{handedOver.does}</figcaption>
      </figure>
    </div>
  )
}
