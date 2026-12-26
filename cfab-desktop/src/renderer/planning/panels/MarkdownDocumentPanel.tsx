// The `markdown-viewer` panel host: one tab per document ref. Run artifacts dispatch through their kind's
// viewer; the legacy `report` and `factory-report` refs of saved layouts are read as run artifacts, and the
// grail, shard, RD and plan cases stay so older layouts keep resolving.
import { useEffect } from 'react'
import { FileQuestion } from 'lucide-react'
import type { IDockviewPanelProps } from 'dockview-react'
import type { MarkdownDocumentPanelParams } from '../../workbench/openEntity'
import { openEntity, runArtifactTitle } from '../../workbench/openEntity'
import { useRunBranch } from '../../factory/useFactory'
import { EmptyState, MarkdownSkeleton, MarkdownViewer } from '../../components/shared'
import { useGrail, usePlan, useRD, useShard } from '../hooks/usePlanning'
import { questGrailFilePath, questShardFilePath } from '../planningDocPath'
import { RunArtifactDocument } from '../../artifacts/RunArtifactDocument'
import { legacyReportFilename, type RunArtifactScope } from '../../../shared/runArtifacts'
import '../planning.css'

const RUN_SCOPE: RunArtifactScope = { kind: 'run' }

function GrailDocument({ epic, quest }: { epic: string; quest: string }) {
  const { data, isLoading } = useGrail(epic, quest)

  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists || !data.content) {
    return <EmptyState icon={FileQuestion} message="No grail synthesized yet" />
  }
  return <MarkdownViewer content={data.content} path={questGrailFilePath(epic, quest)} onOpenEntity={openEntity} />
}

function ShardDocument({ epic, quest, shard }: { epic: string; quest: string; shard: string }) {
  const { data, isLoading } = useShard(epic, quest, shard)

  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists || !data.content) {
    return <EmptyState icon={FileQuestion} message="No shard research documented yet" />
  }
  return <MarkdownViewer content={data.content} path={questShardFilePath(epic, quest, shard)} onOpenEntity={openEntity} />
}

function RDDocument({ epic, feature, rd }: { epic: string; feature: string; rd: string }) {
  const { data, isLoading } = useRD(epic, feature, rd)

  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists || !data.content) {
    return <EmptyState icon={FileQuestion} message="No RD content found" />
  }
  return <MarkdownViewer content={data.content} path={data.path} onOpenEntity={openEntity} />
}

function PlanDocument({ epic, feature, plan }: { epic: string; feature: string; plan: string }) {
  const { data, isLoading } = usePlan(epic, feature, plan)

  if (isLoading && !data) return <MarkdownSkeleton />
  if (!data?.exists || !data.content) {
    return <EmptyState icon={FileQuestion} message="No plan content found" />
  }
  return <MarkdownViewer content={data.content} path={data.path} onOpenEntity={openEntity} />
}

function PanelDocument({ documentRef: ref }: { documentRef: MarkdownDocumentPanelParams['ref'] }) {
  switch (ref.entityType) {
    case 'grail':
      return <GrailDocument epic={ref.ref.epic} quest={ref.ref.quest} />
    case 'shard':
      return <ShardDocument epic={ref.ref.epic} quest={ref.ref.quest} shard={ref.ref.shard} />
    case 'rd':
      return <RDDocument epic={ref.ref.epic} feature={ref.ref.feature} rd={ref.ref.rd} />
    case 'plan':
      return <PlanDocument epic={ref.ref.epic} feature={ref.ref.feature} plan={ref.ref.plan} />
    case 'report':
      return (
        <RunArtifactDocument
          runId={ref.ref.run}
          name={legacyReportFilename(ref.ref.reportType)}
          scope={{ kind: 'mirror', epic: ref.ref.epic, feature: ref.ref.feature }}
        />
      )
    case 'factory-report':
      return <RunArtifactDocument runId={ref.ref.run} name={legacyReportFilename(ref.ref.reportType)} scope={RUN_SCOPE} />
    case 'run-artifact':
      return (
        <RunArtifactDocument
          runId={ref.ref.run}
          name={ref.ref.name}
          kind={ref.ref.kind}
          scope={ref.ref.mirror ? { kind: 'mirror', ...ref.ref.mirror } : RUN_SCOPE}
        />
      )
    default:
      return null
  }
}

export function MarkdownDocumentPanel({ api, params }: IDockviewPanelProps<MarkdownDocumentPanelParams>) {
  const artifactRef = params.ref.entityType === 'run-artifact' ? params.ref.ref : undefined
  const branch = useRunBranch(artifactRef?.run)

  // Retitles tabs opened before the branch was known, including ones restored from a saved layout.
  useEffect(() => {
    if (artifactRef && branch) api.setTitle(runArtifactTitle(artifactRef, branch))
  }, [api, artifactRef, branch])

  return (
    <div className="cfab-markdown-document">
      <PanelDocument documentRef={params.ref} />
    </div>
  )
}

export default MarkdownDocumentPanel
