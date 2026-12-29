import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import { Archive, Lightbulb } from 'lucide-react'
import type { FeatureSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import { ContextMenu, type ContextMenuItem } from '../components/shared'
import { statusConfig } from '../components/shared/StatusBadge'
import { BotFaces } from '../bots/BotFaces'
import { useBotsOn } from './planningSessions'
import './planning.css'

export interface FeatureRowProps {
  epicSlug: string
  feature: FeatureSummary
  capabilities: VerbCapabilityMap | null
  onOpenEntity: (ref: EntityRef) => void
}

interface MenuState {
  x: number
  y: number
}

export function FeatureRow({ epicSlug, feature, capabilities, onOpenEntity }: FeatureRowProps) {
  const [menu, setMenu] = useState<MenuState | null>(null)
  const bots = useBotsOn({ kind: 'feature', epic: epicSlug, feature: feature.slug })
  const dotColor = statusConfig[feature.status]?.color ?? 'var(--cfab-status-neutral)'
  const archiveAvailable = capabilities?.['archive-feature']?.available ?? false

  function handleOpen(): void {
    onOpenEntity({ entityType: 'feature', ref: { epic: epicSlug, feature: feature.slug } })
  }

  function handleContextMenu(event: ReactMouseEvent): void {
    event.preventDefault()
    setMenu({ x: event.clientX, y: event.clientY })
  }

  const menuItems: ContextMenuItem[] = [
    { label: 'Open', action: handleOpen },
    {
      label: 'Archive',
      icon: Archive,
      destructive: true,
      disabled: !archiveAvailable,
      tooltip: archiveAvailable ? undefined : 'Archive — CLI verb not yet available',
      // Does nothing yet: no mutation is wired, although the entry is enabled when the CLI has `archive-feature`.
      action: () => {}
    }
  ]

  return (
    <div className="cfab-planning-row__leaf-wrap cfab-row-with-bots">
      <button
        type="button"
        className="cfab-planning-row__leaf"
        onClick={handleOpen}
        onContextMenu={handleContextMenu}
      >
        <Lightbulb size={12} className="cfab-planning-row__icon" aria-hidden="true" />
        <span className="cfab-planning-row__dot" style={{ background: dotColor }} aria-hidden="true" />
        <span className="cfab-planning-row__name">{feature.name}</span>
        {feature.type === 'dev_frd' && <span className="cfab-planning-row__tag">Dev FRD</span>}
      </button>
      <BotFaces bots={bots} work={{ kind: 'feature', epic: epicSlug, feature: feature.slug }} />
      {menu && <ContextMenu items={menuItems} x={menu.x} y={menu.y} onClose={() => setMenu(null)} />}
    </div>
  )
}

export default FeatureRow
