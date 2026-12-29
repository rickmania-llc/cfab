import { useRef, useState } from 'react'
import { Plus } from 'lucide-react'
import type { Feature } from '../../shared/types/planning'
import { botsForFeature, botsOnCard, type BotForFeature, type Work } from '../../shared/bots/botWork'
import { BotChips } from '../bots/BotChips'
import { useKnownRuns } from '../factory/knownRuns'
import { keepFromCard } from '../bots/keepFromCard'
import { ContextMenu, toastCliError } from '../components/shared'
import { useSendBot } from '../bots/useSendBot'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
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
  const button = useRef<HTMLButtonElement>(null)
  const [menu, setMenu] = useState<{ x: number; y: number; bots: BotForFeature[] } | null>(null)
  const sendBot = useSendBot()
  const runs = useKnownRuns()

  function open(): void {
    const box = button.current?.getBoundingClientRect()
    setMenu({ x: box?.left ?? 0, y: (box?.bottom ?? 0) + 4, bots: botsForFeature(epicSlug, feature, runs) })
  }

  function send({ request }: BotForFeature): void {
    void sendBot({ ...request, on: feature.name }).catch((error: unknown) => toastCliError({ message: error instanceof Error ? error.message : String(error) }))
  }

  return (
    <span onClick={keepFromCard} onKeyDown={keepFromCard}>
      <button ref={button} type="button" className="cfab-bot-chip cfab-bot-chip--empty" onClick={open}>
        <Plus size={13} aria-hidden="true" /> Send a bot
      </button>
      {menu && (
        <ContextMenu
          x={menu.x}
          y={menu.y}
          items={menu.bots.map((bot) => ({
            label: bot.label,
            icon: AGENT_TYPE_ICONS[bot.request.agentType],
            disabled: bot.reason !== null,
            tooltip: bot.reason ?? undefined,
            action: () => send(bot)
          }))}
          onClose={() => setMenu(null)}
        />
      )}
    </span>
  )
}
