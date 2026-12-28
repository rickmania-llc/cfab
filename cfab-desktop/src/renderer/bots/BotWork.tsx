import { Folder, Lightbulb, Map as MapIcon, Mountain, Play, type LucideIcon } from 'lucide-react'
import type { BotLink, SessionInfo } from '../../shared/ipc'
import { titleOfLink, workText } from '../../shared/bots/botText'

const KIND_ICONS: Record<BotLink['kind'], LucideIcon> = {
  epic: Mountain,
  feature: Lightbulb,
  roadmap: MapIcon,
  project: Folder,
  run: Play
}

/** The epic and the work of a bot, or its folder. */
export function BotWork({ bot }: { bot: Pick<SessionInfo, 'link' | 'cwd'> }) {
  const { link } = bot
  const Icon = link ? KIND_ICONS[link.kind] : Folder
  const hasEpic = link?.epicTitle && link.kind !== 'epic' && link.kind !== 'project'
  return (
    <span className="cfab-bot-work" title={workText(bot)}>
      {hasEpic && (
        <>
          <Mountain size={13} aria-hidden="true" />
          <span className="cfab-bot-work__epic">{link.epicTitle}</span>
          <span className="cfab-bot-work__slash">/</span>
        </>
      )}
      <Icon size={13} aria-hidden="true" className={link?.kind === 'feature' || link?.kind === 'run' ? 'cfab-bot-work__feature' : undefined} />
      <span className="cfab-bot-work__title">{hasEpic ? titleOfLink(link) : workText(bot)}</span>
    </span>
  )
}
