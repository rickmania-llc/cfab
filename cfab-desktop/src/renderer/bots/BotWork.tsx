import { Folder, Lightbulb, Map as MapIcon, Mountain, Pencil, Play, type LucideIcon } from 'lucide-react'
import type { BotLink, SessionInfo } from '../../shared/ipc'
import { entityOfLink, workTag } from '../../shared/bots/botWork'
import { titleOfLink } from '../../shared/bots/botText'
import { keepFromCard } from './keepFromCard'
import { showWork } from './showWork'

const KIND_ICONS: Record<BotLink['kind'], LucideIcon> = {
  epic: Mountain,
  feature: Lightbulb,
  roadmap: MapIcon,
  project: Folder,
  run: Play
}

/** The epic and the work of a bot, or its folder. It leads to the page of the work when there is one here. */
export function BotWork({ bot, onChange }: { bot: Pick<SessionInfo, 'link' | 'cwd'>; onChange?: () => void }) {
  return onChange
    ? <span className="cfab-bot-work-change"><Tag bot={bot} /><ChangeButton onChange={onChange} /></span>
    : <Tag bot={bot} />
}

function ChangeButton({ onChange }: { onChange: () => void }) {
  return (
    <button
      type="button"
      className="cfab-bot-work__pencil"
      title="Change its work"
      aria-label="Change its work"
      onKeyDown={keepFromCard}
      onClick={(event) => {
        event.stopPropagation()
        onChange()
      }}
    >
      <Pencil size={11} aria-hidden="true" />
    </button>
  )
}

function Tag({ bot }: { bot: Pick<SessionInfo, 'link' | 'cwd'> }) {
  const { link } = bot
  const { text, tooltip } = workTag(bot)
  const Icon = link ? KIND_ICONS[link.kind] : Folder
  const hasEpic = link?.epicTitle && link.kind !== 'epic' && link.kind !== 'project'
  const words = (
    <>
      {hasEpic && (
        <>
          <Mountain size={13} aria-hidden="true" />
          <span className="cfab-bot-work__epic">{link.epicTitle}</span>
          <span className="cfab-bot-work__slash">/</span>
        </>
      )}
      <Icon size={13} aria-hidden="true" className={link?.kind === 'feature' || link?.kind === 'run' ? 'cfab-bot-work__feature' : undefined} />
      <span className="cfab-bot-work__title">{hasEpic ? titleOfLink(link) : text}</span>
    </>
  )
  if (!entityOfLink(link)) return <span className="cfab-bot-work" title={tooltip}>{words}</span>
  return (
    <button
      type="button"
      className="cfab-bot-work cfab-bot-work--link"
      title={tooltip}
      onKeyDown={keepFromCard}
      onClick={(event) => {
        event.stopPropagation()
        void showWork(link).catch((error: unknown) => console.error('[bots] showing the work failed:', error))
      }}
    >
      {words}
    </button>
  )
}
