// The `feature-detail` panel host. Its params hold the feature's identity and its view state (tab and the
// selected RD, plan, run and run artifact); every local change writes through `api.updateParameters`, so
// the view restores with the layout and `openEntity` can re-point an open panel the same way.
import type { IDockviewPanelProps } from 'dockview-react'
import type { FeatureDetailPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { FeatureDetail } from '../FeatureDetail'
import { legacyReportFilename } from '../../../shared/runArtifacts'

export function FeatureDetailPanel({ api, params }: IDockviewPanelProps<FeatureDetailPanelParams>) {
  return (
    <FeatureDetail
      epicSlug={params.epic}
      featureSlug={params.feature}
      tab={params.tab ?? null}
      onTabChange={(tab) => api.updateParameters({ tab })}
      selectedRD={params.selectedRD ?? null}
      onSelectedRDChange={(rd) => api.updateParameters({ selectedRD: rd })}
      selectedPlan={params.selectedPlan ?? null}
      onSelectedPlanChange={(plan) => api.updateParameters({ selectedPlan: plan })}
      selectedRunId={params.selectedRunId ?? null}
      onSelectedRunIdChange={(runId) => api.updateParameters({ selectedRunId: runId })}
      selectedArtifact={
        params.selectedArtifact !== undefined
          ? params.selectedArtifact
          : params.selectedReportType
            ? legacyReportFilename(params.selectedReportType)
            : null
      }
      onSelectedArtifactChange={(name) => api.updateParameters({ selectedArtifact: name, selectedReportType: undefined })}
      onOpenEntity={openEntity}
    />
  )
}

export default FeatureDetailPanel
