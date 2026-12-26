// EpicDetailPanel (RD d11-planning-panels R4/R8) -- the Dockview panel-host
// wrapper registered at the `epic-detail` panel-registry name, replacing
// D:7's placeholder stub. `params.epic` is identity-only (D:7 rule);
// `params.tab`/`params.featuresView` are the panel-local view state, and
// the Dockview params ARE the single source of truth for them (stateless
// write-through via `api.updateParameters`, same convention as
// `QuestDetailPanel.tsx`/`FeatureDetailPanel.tsx`) so they restore on
// reopen/perspective-restore. `tab` stays undefined until explicitly
// chosen -- the web default (Features) is `EpicDetail`'s own call.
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
