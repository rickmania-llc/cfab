import type { SessionInfo } from '../../shared/ipc'
import { hasFinished } from '../../shared/bots/nextStep'
import { useFeature } from '../planning/hooks/usePlanning'
import { NextStepButton } from './NextStepButton'

/** The next step of the feature that a bot has just finished its work on. */
export function NextStepOfBot({ bot, className }: { bot: SessionInfo; className?: string }) {
  const { link } = bot
  return hasFinished(bot) && link?.epic && link.feature ? <Step epic={link.epic} slug={link.feature} bot={bot} className={className} /> : null
}

function Step({ epic, slug, bot, className }: { epic: string; slug: string; bot: SessionInfo; className?: string }) {
  const { data } = useFeature(epic, slug)
  return <NextStepButton epic={epic} feature={data?.slug === slug ? data : undefined} from={bot} className={className} />
}
