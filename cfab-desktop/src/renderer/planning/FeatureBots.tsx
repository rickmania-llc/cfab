import { useState } from 'react'
import { Plus } from 'lucide-react'
import type { Feature } from '../../shared/types/planning'
import { botsOnCard, type Work } from '../../shared/bots/botWork'
import { BotChips } from '../bots/BotChips'
import { keepFromCard } from '../bots/keepFromCard'
import { SendBotDialog } from '../bots/SendBotDialog'
import { useBotsOn } from './planningSessions'

type FeatureFacts = Pick<Feature, 'slug' | 'name' | 'type' | 'status' | 'plans' | 'factory_runs'>

export interface FeatureBotsProps {
  epicSlug: string
  feature: FeatureFacts
  /** The rows beside it show the bots of their step. */
  hasRows?: boolean
}

/** The bots on a feature that have no row of their own, or the button that sends one while there is none at all. */
export function FeatureBots({ epicSlug, feature, hasRows }: FeatureBotsProps) {
  const bots = useBotsOn({ kind: 'feature', epic: epicSlug, feature: feature.slug })
  const work: Work = { kind: 'feature', epic: epicSlug, feature: feature.slug }
  return bots.length > 0 ? <BotChips bots={hasRows ? botsOnCard(bots).foot : bots} work={work} /> : <SendToFeature epicSlug={epicSlug} feature={feature} />
}

function SendToFeature({ epicSlug, feature }: FeatureBotsProps) {
  const [isOpen, setIsOpen] = useState(false)
  return (
    <span onClick={keepFromCard} onKeyDown={keepFromCard}>
      <button type="button" className="cfab-bot-chip cfab-bot-chip--empty" onClick={() => setIsOpen(true)}>
        <Plus size={13} aria-hidden="true" /> Send a bot
      </button>
      {isOpen && (
        <SendBotDialog work={{ ref: { kind: 'feature', epic: epicSlug, feature: feature.slug }, title: feature.name }} onClose={() => setIsOpen(false)} />
      )}
    </span>
  )
}
