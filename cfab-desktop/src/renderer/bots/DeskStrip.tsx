import { Check } from 'lucide-react'
import type { SessionInfo } from '../../shared/ipc'
import type { Feature } from '../../shared/types/planning'
import { stripOf } from '../../shared/bots/desk'
import { BotFace } from './BotFace'

/** Where the bot's feature is on its way from the FRD to the review. */
export function DeskStrip({ bot, feature }: { bot: SessionInfo; feature: Feature | undefined }) {
  const steps = stripOf(bot, feature)
  if (!steps) return null
  return (
    <ol className="cfab-desk-strip" aria-label="Steps of its feature">
      {steps.map(({ key, name, state, hasFace }) => (
        <li key={key} className={`cfab-desk-strip__step cfab-desk-strip__step--${state}`} aria-current={state === 'current' ? 'step' : undefined}>
          {hasFace
            ? <BotFace job={bot.job} look={bot.look} need={bot.need} size={26} isHidden />
            : <span className="cfab-desk-strip__mark" aria-hidden="true">{state === 'done' && <Check size={12} />}</span>}
          <span>{name}</span>
          {state === 'done' && <span className="cfab-desk-strip__done">, done</span>}
        </li>
      ))}
    </ol>
  )
}
