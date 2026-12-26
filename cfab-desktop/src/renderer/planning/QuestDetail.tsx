// QuestDetail (RD d11-planning-panels R5, component-catalog §5.7; PORT of
// `QuestDetailPage` content). Header: Compass icon + quest name +
// StatusBadge; the retired "Run Shards" (`quest_create`, chain) and
// "Synthesize Grail" (`grail_synthesize`) agent affordances are severed --
// staged `/cfab-planner` commands via `sessions.spawn` (quest-attached),
// no `AgentPromptDialog`. Body: REWORKED to mirror the web
// `QuestDetailPage` layout (web-parity containment): internal
// Goal | Shards (n) | Grail tabs. The Shards tab is a master-detail split --
// fixed-width shard list left, the selected shard's research doc rendered
// inline right; the Grail tab is the full-width synthesized markdown (shown
// only once the quest is complete or a grail exists, same gate as the web).
// Quest is the LOWEST-level entity with its own Dockview tab -- shard/grail
// clicks stay contained here (`openEntity` routes those refs back into this
// panel via tab/selection params), never a separate `markdown-viewer` tab.
import { Award, Compass, FileQuestion, FileSearch, Play, Zap } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import {
  EmptyState,
  MarkdownSkeleton,
  MarkdownViewer,
  ProgressBadge,
  StatusBadge,
  Tab,
  TabPanel,
  Tabs,
  TabsList,
  toastCliError
} from '../components/shared'
import { useGrail, useQuest, useShard } from './hooks/usePlanning'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { openPlanningBoardPanel } from '../workbench/openEntity'
import { questGrailFilePath, questShardFilePath } from './planningDocPath'
import { GoalSection } from './GoalSection'
import { ShardList } from './ShardList'
import './planning.css'
import './questDetail.css'

export type QuestDetailTab = 'goal' | 'shards' | 'grail'

export interface QuestDetailProps {
  epicSlug: string
  questSlug: string
  tab: QuestDetailTab
  onTabChange: (tab: QuestDetailTab) => void
  selectedShard: string | null
  onSelectedShardChange: (shard: string | null) => void
  onOpenEntity: (ref: EntityRef) => void
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

/** The Shards tab's right pane -- the selected shard's research doc, inline (web parity: shard header + markdown, never a separate tab). */
function ShardDocumentPane({
  epicSlug,
  questSlug,
  shardSlug,
  onOpenEntity
}: {
  epicSlug: string
  questSlug: string
  shardSlug: string
  onOpenEntity: (ref: EntityRef) => void
}) {
  const { data: shardDoc, isLoading } = useShard(epicSlug, questSlug, shardSlug)

  if (isLoading && !shardDoc) return <MarkdownSkeleton />
  if (!shardDoc?.exists || !shardDoc.content) {
    return <EmptyState icon={FileQuestion} message="No shard research documented yet" />
  }
  return (
    <>
      <div className="cfab-detail-split__doc-header">
        <h3 className="cfab-detail-split__doc-title">{shardDoc.question}</h3>
        <StatusBadge status={shardDoc.status} type="shard" />
      </div>
      <MarkdownViewer
        content={shardDoc.content}
        path={questShardFilePath(epicSlug, questSlug, shardSlug)}
        onOpenEntity={onOpenEntity}
      />
    </>
  )
}

export function QuestDetail({
  epicSlug,
  questSlug,
  tab,
  onTabChange,
  selectedShard,
  onSelectedShardChange,
  onOpenEntity
}: QuestDetailProps) {
  const { data: quest, isLoading } = useQuest(epicSlug, questSlug)
  // Grail fetched eagerly alongside the quest (web parity) -- it drives the
  // conditional Grail tab, not just the tab's own body.
  const { data: grail } = useGrail(epicSlug, questSlug)
  const openTerminal = useOpenTerminal()

  if (isLoading && !quest) return <MarkdownSkeleton />

  if (!quest) {
    return (
      <EmptyState
        icon={FileQuestion}
        message="Quest not found"
        hint="It may have been deleted, or the slug no longer resolves in the planning store."
      />
    )
  }

  const attachment = { type: 'quest' as const, ref: `${epicSlug}/${questSlug}` }
  const hasGrail = Boolean(grail?.exists && grail.content)
  const completedShards = quest.shard_map.filter((shard) => shard.status === 'complete').length
  // Web-parity button gating: Run Shards only while incomplete shards
  // remain; Synthesize Grail only once every shard is done -- both hidden
  // entirely once the quest itself is complete.
  const canRunShards = quest.status !== 'complete' && quest.shard_map.length > 0 && completedShards < quest.shard_map.length
  const canSynthesize = quest.status !== 'complete' && quest.shard_map.length > 0 && completedShards === quest.shard_map.length

  function handleRunShards(): void {
    void openTerminal({
      agentType: 'planner',
      attachment,
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` run shards for quest: ${questSlug} in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleSynthesizeGrail(): void {
    void openTerminal({
      agentType: 'planner',
      attachment,
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` synthesize grail for quest: ${questSlug} in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  return (
    <div className="cfab-quest-detail">
      {/* Web-parity page header: breadcrumb / title row with gated colored
          action buttons / goal-summary paragraph / meta row (shard
          progress, related-project pills, "Used by" feature pills). */}
      <div className="cfab-page-header">
        <div className="cfab-breadcrumb">
          <button type="button" onClick={() => openPlanningBoardPanel()}>
            Planning
          </button>
          <span>/</span>
          <button type="button" onClick={() => onOpenEntity({ entityType: 'epic', ref: { epic: epicSlug } })}>
            {epicSlug}
          </button>
          <span>/</span>
          <span className="cfab-breadcrumb__current">{quest.name}</span>
        </div>

        <div className="cfab-page-header__title-row">
          <Compass size={22} className="cfab-page-header__title-icon" aria-hidden="true" />
          <h1 className="cfab-page-header__title">{quest.name}</h1>
          <div className="cfab-page-header__actions">
            {canRunShards && (
              <button type="button" className="cfab-action-button cfab-action-button--purple" onClick={handleRunShards}>
                <Play size={13} aria-hidden="true" /> Run Shards
              </button>
            )}
            {canSynthesize && (
              <button
                type="button"
                className="cfab-action-button cfab-action-button--amber"
                onClick={handleSynthesizeGrail}
              >
                <Zap size={13} aria-hidden="true" /> Synthesize Grail
              </button>
            )}
            <StatusBadge status={quest.status} type="quest" />
          </div>
        </div>

        {quest.goal_summary?.trim() && <p className="cfab-page-header__summary">{quest.goal_summary}</p>}

        <div className="cfab-page-header__meta">
          <span className="cfab-page-header__meta-item">
            <FileSearch size={14} aria-hidden="true" />
            <ProgressBadge current={completedShards} total={quest.shard_map.length} label="Shards" />
          </span>
          {quest.related_projects.map((projectId) => (
            <span key={projectId} className="cfab-planning-pill">
              {projectId}
            </span>
          ))}
          {quest.referenced_by_features.length > 0 && (
            <span className="cfab-page-header__meta-item">
              <span className="cfab-page-header__meta-label">Used by:</span>
              {quest.referenced_by_features.map((featureSlug) => (
                <span key={featureSlug} className="cfab-planning-pill cfab-planning-pill--yellow">
                  {featureSlug}
                </span>
              ))}
            </span>
          )}
        </div>
      </div>

      <Tabs
        value={tab}
        onChange={(value) => onTabChange(value as QuestDetailTab)}
        className="cfab-quest-detail__tabs"
      >
        <TabsList>
          <Tab value="goal">Goal</Tab>
          <Tab value="shards">Shards ({quest.shard_map.length})</Tab>
          {/* Same gate as the web: the tab button appears once the quest is
              complete or a grail exists; the panel itself always renders (a
              stale `tab: 'grail'` param degrades to the empty state, not a
              blank body). */}
          {(quest.status === 'complete' || hasGrail) && <Tab value="grail">Grail</Tab>}
        </TabsList>

        <TabPanel value="goal" className="cfab-quest-detail__panel">
          <GoalSection quest={quest} />
        </TabPanel>

        <TabPanel value="shards" className="cfab-quest-detail__panel cfab-quest-detail__panel--split">
          <div className="cfab-detail-split">
            <div className="cfab-detail-split__list">
              <ShardList shards={quest.shard_map} selectedShard={selectedShard} onSelectShard={onSelectedShardChange} />
            </div>
            <div className="cfab-detail-split__doc">
              {selectedShard ? (
                <ShardDocumentPane
                  epicSlug={epicSlug}
                  questSlug={questSlug}
                  shardSlug={selectedShard}
                  onOpenEntity={onOpenEntity}
                />
              ) : (
                <EmptyState icon={FileQuestion} message="Select a shard to view its content" />
              )}
            </div>
          </div>
        </TabPanel>

        <TabPanel value="grail" className="cfab-quest-detail__panel">
          {grail?.exists && grail.content ? (
            <MarkdownViewer
              content={grail.content}
              path={questGrailFilePath(epicSlug, questSlug)}
              onOpenEntity={onOpenEntity}
            />
          ) : (
            <EmptyState
              icon={Award}
              message="No grail synthesized yet"
              hint="The grail will be generated when all shards are complete."
            />
          )}
        </TabPanel>
      </Tabs>
    </div>
  )
}

export default QuestDetail
