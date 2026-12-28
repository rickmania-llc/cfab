import { useRef, useState } from 'react'
import { Plus } from 'lucide-react'
import type { Feature } from '../../shared/types/planning'
import { botsForFeature, type BotForFeature } from '../../shared/bots/botWork'
import { executedHolds } from '../../shared/reviewState'
import { BotChips } from '../bots/BotChips'
import { keepFromCard } from '../bots/keepFromCard'
import { ContextMenu, toastCliError } from '../components/shared'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { useBotsOn } from './planningSessions'

type FeatureFacts = Pick<Feature, 'slug' | 'type' | 'status' | 'plans' | 'factory_runs'>

export interface FeatureBotsProps {
  epicSlug: string
  feature: FeatureFacts
}

/** The bots on a feature, or the button that sends one. */
export function FeatureBots({ epicSlug, feature }: FeatureBotsProps) {
  const bots = useBotsOn({ kind: 'feature', epic: epicSlug, feature: feature.slug })
  return bots.length > 0 ? <BotChips bots={bots} /> : <SendToFeature epicSlug={epicSlug} feature={feature} />
}

function SendToFeature({ epicSlug, feature }: FeatureBotsProps) {
  const button = useRef<HTMLButtonElement>(null)
  const [menu, setMenu] = useState<{ x: number; y: number; bots: BotForFeature[] } | null>(null)
  const openTerminal = useOpenTerminal()

  /** Read only now, because a page has many cards: the review needs the run's folder. */
  async function open(): Promise<void> {
    const box = button.current?.getBoundingClientRect()
    const [hold] = executedHolds(feature)
    const isRunHere = hold !== undefined && (await window.cfab.store.getRun(hold.run_id).catch(() => null)) !== null
    setMenu({ x: box?.left ?? 0, y: (box?.bottom ?? 0) + 4, bots: botsForFeature(epicSlug, feature, isRunHere) })
  }

  function send({ request }: BotForFeature): void {
    void openTerminal(request).catch((error: unknown) => toastCliError({ message: error instanceof Error ? error.message : String(error) }))
  }

  return (
    <span onClick={keepFromCard} onKeyDown={keepFromCard}>
      <button ref={button} type="button" className="cfab-bot-chip cfab-bot-chip--empty" onClick={() => void open()}>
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
