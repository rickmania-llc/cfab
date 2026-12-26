// FeatureRow (RD d11-planning-panels R1, component-catalog §5.1 -- Level 2
// of the PlanningTree). Lightbulb icon + feature name + status dot + a
// `dev_frd` tag when `feature.type === 'dev_frd'`. Opens `feature-detail`
// via `onOpenEntity` (R8); the right-click context menu offers Open /
// Create RDs / Create Plans (staged `/cfab-planner` commands via
// `sessions.spawn` -- the PORT of `FeatureCard`'s `+RDs`/`+Plans`
// `useOpenTerminal` quick actions, already on the survivor pattern, R1
// Notes) / Archive (capability-gated -- `archive-feature` is a D:1 item,
// CLI Verb Audit).
import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import { Archive, Lightbulb } from 'lucide-react'
import type { FeatureSummary } from '../../shared/types/planning'
import type { EntityRef } from '../../shared/entity'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import { ContextMenu, type ContextMenuItem, toastCliError } from '../components/shared'
import { statusConfig } from '../components/shared/StatusBadge'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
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

function reportSpawnFailure(err: unknown): void {
  toastCliError({ message: err instanceof Error ? err.message : String(err) })
}

export function FeatureRow({ epicSlug, feature, capabilities, onOpenEntity }: FeatureRowProps) {
  const [menu, setMenu] = useState<MenuState | null>(null)
  const openTerminal = useOpenTerminal()
  const dotColor = statusConfig[feature.status]?.color ?? 'var(--cfab-status-neutral)'
  const archiveAvailable = capabilities?.['archive-feature']?.available ?? false
  const attachment = { type: 'feature' as const, ref: `${epicSlug}/${feature.slug}` }

  function handleOpen(): void {
    onOpenEntity({ entityType: 'feature', ref: { epic: epicSlug, feature: feature.slug } })
  }

  function handleCreateRDs(): void {
    void openTerminal({
      agentType: 'planner',
      attachment,
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` create rds for feature: ${feature.slug} in epic: ${epicSlug}` }
    }).catch(reportSpawnFailure)
  }

  function handleCreatePlans(): void {
    void openTerminal({
      agentType: 'planner',
      attachment,
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` create plans for feature: ${feature.slug} in epic: ${epicSlug}` }
    }).catch(reportSpawnFailure)
  }

  function handleContextMenu(event: ReactMouseEvent): void {
    event.preventDefault()
    setMenu({ x: event.clientX, y: event.clientY })
  }

  const menuItems: ContextMenuItem[] = [
    { label: 'Open', action: handleOpen },
    { label: 'Create RDs', action: handleCreateRDs },
    { label: 'Create Plans', action: handleCreatePlans },
    {
      label: 'Archive',
      icon: Archive,
      destructive: true,
      disabled: !archiveAvailable,
      tooltip: archiveAvailable ? undefined : 'Archive — CLI verb not yet available',
      // Unreachable today (D:1-gated); once D:1 ships `archive-feature` this
      // wires to `cli.mutate('archive-feature', { epicSlug, featureSlug })`
      // (D:5's `VERB_MAP` already carries the matching `CliMutateArgsMap`
      // entry -- see `verbMap.ts`).
      action: () => {}
    }
  ]

  return (
    <div className="cfab-planning-row__leaf-wrap">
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
      {menu && <ContextMenu items={menuItems} x={menu.x} y={menu.y} onClose={() => setMenu(null)} />}
    </div>
  )
}

export default FeatureRow
