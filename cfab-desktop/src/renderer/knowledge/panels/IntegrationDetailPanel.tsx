import type { IDockviewPanelProps } from 'dockview-react'
import type { IntegrationDetailPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { IntegrationDetail } from '../IntegrationDetail'

export function IntegrationDetailPanel({ params }: IDockviewPanelProps<IntegrationDetailPanelParams>) {
  return <IntegrationDetail integrationId={params.integrationId} onOpenEntity={openEntity} />
}

export default IntegrationDetailPanel
