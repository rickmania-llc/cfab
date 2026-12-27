// `tab` and `featuresView` live in the Dockview params, so they restore on reopen.
import type { IDockviewPanelProps } from 'dockview-react'
import type { EpicDetailPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { EpicDetail } from '../EpicDetail'

export function EpicDetailPanel({ api, params }: IDockviewPanelProps<EpicDetailPanelParams>) {
  return (
    <EpicDetail
      epicSlug={params.epic}
      tab={params.tab ?? null}
      onTabChange={(tab) => api.updateParameters({ tab })}
      featuresView={params.featuresView ?? null}
      onFeaturesViewChange={(featuresView) => api.updateParameters({ featuresView })}
      onOpenEntity={openEntity}
    />
  )
}

export default EpicDetailPanel
