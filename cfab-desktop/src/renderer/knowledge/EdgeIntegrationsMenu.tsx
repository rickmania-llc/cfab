// The picker a multi-integration edge opens: one row per integration on
// that project pair, each opening its integration detail. A single-
// integration edge never reaches here -- `KnowledgeGraph` opens that one
// directly on click. Same D:8 `ContextMenu` primitive as the node menu, so
// the two graph popups share placement, clamping, and keyboard handling.
import type { EntityRef } from '../../shared/entity'
import type { Integration } from '../../shared/types/knowledge'
import { ContextMenu, type ContextMenuItem } from '../components/shared'
import { integrationTypeMeta } from './integrationTypes'

export interface EdgeIntegrationsMenuState {
  x: number
  y: number
  integrations: readonly Integration[]
}

export interface EdgeIntegrationsMenuProps {
  state: EdgeIntegrationsMenuState
  onOpenEntity: (ref: EntityRef) => void
  onClose: () => void
}

export function EdgeIntegrationsMenu({ state, onOpenEntity, onClose }: EdgeIntegrationsMenuProps) {
  const items: ContextMenuItem[] = state.integrations.map((integration) => {
    const meta = integrationTypeMeta(integration.type)
    return {
      label: integration.name,
      icon: meta.icon,
      tooltip: `${meta.label} \u00b7 ${integration.status}`,
      action: () => onOpenEntity({ entityType: 'integration', ref: { slug: integration.id } })
    }
  })

  return <ContextMenu items={items} x={state.x} y={state.y} onClose={onClose} />
}

export default EdgeIntegrationsMenu
