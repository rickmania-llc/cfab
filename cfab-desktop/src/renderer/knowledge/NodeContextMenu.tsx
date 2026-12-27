// No view lists one project's integrations, so "Show integrations" opens the first one.
import { Eye, Map as MapIcon, Waypoints } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import type { Integration } from '../../shared/types/knowledge'
import { ContextMenu, type ContextMenuItem } from '../components/shared'

export interface NodeContextMenuState {
  x: number
  y: number
  projectId: string
}

export interface NodeContextMenuProps {
  state: NodeContextMenuState
  integrations: readonly Integration[]
  onOpenEntity: (ref: EntityRef) => void
  onClose: () => void
}

export function NodeContextMenu({ state, integrations, onOpenEntity, onClose }: NodeContextMenuProps) {
  const projectIntegrations = integrations.filter((integration) => integration.projects.includes(state.projectId))
  const firstIntegration = projectIntegrations[0]

  const items: ContextMenuItem[] = [
    {
      label: 'Open overview',
      icon: Eye,
      action: () => onOpenEntity({ entityType: 'project', ref: { project: state.projectId } })
    },
    {
      label: 'Open code map',
      icon: MapIcon,
      action: () => onOpenEntity({ entityType: 'code-map-node', ref: { project: state.projectId, path: '' } })
    },
    {
      label: 'Show integrations',
      icon: Waypoints,
      disabled: !firstIntegration,
      tooltip: firstIntegration ? undefined : 'No integrations for this project',
      action: () => firstIntegration && onOpenEntity({ entityType: 'integration', ref: { slug: firstIntegration.id } })
    }
  ]

  return <ContextMenu items={items} x={state.x} y={state.y} onClose={onClose} />
}

export default NodeContextMenu
