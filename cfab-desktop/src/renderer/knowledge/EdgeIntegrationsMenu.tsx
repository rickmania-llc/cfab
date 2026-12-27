// The picker for an edge that stands for several integrations; an edge with only one opens it directly.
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
