// IntegrationDetailPanel (RD d10-knowledge-panels R7) -- the Dockview
// panel-host wrapper registered at `integration-detail`, replacing D:7's
// placeholder stub. `params`=identity only; `IntegrationDetail` owns its
// own data-fetch.
import type { IDockviewPanelProps } from 'dockview-react'
import type { IntegrationDetailPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { IntegrationDetail } from '../IntegrationDetail'

export function IntegrationDetailPanel({ params }: IDockviewPanelProps<IntegrationDetailPanelParams>) {
  return <IntegrationDetail integrationId={params.integrationId} onOpenEntity={openEntity} />
}

export default IntegrationDetailPanel
