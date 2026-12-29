import type { SessionInfo } from '../../shared/ipc'
import { helperHeads } from '../../shared/bots/smallCard'
import { BotFace } from './BotFace'

/** The helper agents of a bot, as small heads of its own kind. They are no buttons. */
export function HelperHeads({ bot }: { bot: SessionInfo }) {
  const { heads, more, text, titles } = helperHeads(bot.helpers)
  if (heads.length === 0) return null
  return (
    <p className="cfab-helper-heads" title={titles}>
      <span aria-hidden="true" className="cfab-helper-heads__heads">
        {heads.map(({ id }) => <BotFace key={id} job={bot.job} look="working" size={18} isHidden />)}
        {more && <span>{more}</span>}
      </span>
      <span>{text}</span>
    </p>
  )
}
