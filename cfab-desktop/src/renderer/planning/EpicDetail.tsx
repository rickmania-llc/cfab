import { useState } from 'react'
import { ArrowLeft, Compass, FileQuestion, Lightbulb, Mountain, Trash2, Zap } from 'lucide-react'
import { useShallow } from 'zustand/react/shallow'
import type { EntityRef } from '../../shared/entity'
import {
  ConfirmDialog,
  EmptyState,
  MarkdownSkeleton,
  MarkdownViewer,
  StatusBadge,
  Tab,
  TabPanel,
  Tabs,
  TabsList,
  ViewToggle,
  toastCliError,
  toastCliSuccess,
  type ViewToggleOption
} from '../components/shared'
import { useEpic, useUpdateEpicStatus, useDeleteEpic, useRoadmaps } from './hooks/usePlanning'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { useSendBot } from '../bots/useSendBot'
import { openPlanningBoardPanel } from '../workbench/openEntity'
import { epicDescriptionFilePath } from './planningDocPath'
import { botsHere } from '../../shared/bots/botWork'
import { BotFaces } from '../bots/BotFaces'
import { EarlierBots } from '../bots/EarlierBots'
import { useBotsStore } from '../bots/botsStore'
import { sessionsForEpic, useWhyNoDelete } from './planningSessions'
import { RoadmapStrip } from './roadmap/RoadmapStrip'
import { roadmapDeleteNote } from '../../shared/roadmap/roadmapSummary'
import { QuestCard } from './QuestCard'
import { FeatureCard } from './FeatureCard'
import './planning.css'
import './epicDetail.css'

export type EpicDetailTab = 'overview' | 'quests' | 'features'
export type EpicFeaturesView = 'active' | 'executed'

export interface EpicDetailProps {
  epicSlug: string
  /** `null` until the user picks a tab; Features is shown then. */
  tab: EpicDetailTab | null
  onTabChange: (tab: EpicDetailTab) => void
  featuresView: EpicFeaturesView | null
  onFeaturesViewChange: (view: EpicFeaturesView) => void
  onOpenEntity: (ref: EntityRef) => void
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function EpicDetail({ epicSlug, tab, onTabChange, featuresView, onFeaturesViewChange, onOpenEntity }: EpicDetailProps) {
  const [confirmDelete, setConfirmDelete] = useState(false)

  const { data: epic, isLoading } = useEpic(epicSlug)
  const { capabilities } = useCliCapabilities()
  const bots = useBotsStore(useShallow((state) => sessionsForEpic(state.sessions, epicSlug)))
  const whyNoDelete = useWhyNoDelete(epicSlug)
  const { updateEpicStatus, isPending: statusPending } = useUpdateEpicStatus()
  const { deleteEpic, isPending: deletePending } = useDeleteEpic()
  const sendBot = useSendBot()
  const roadmaps = useRoadmaps()

  if (isLoading && !epic) return <MarkdownSkeleton />

  if (!epic) {
    return (
      <EmptyState
        icon={FileQuestion}
        message="Epic not found"
        hint="It may have been deleted, or the slug no longer resolves in the planning store."
      />
    )
  }

  const attachment = { type: 'epic' as const, ref: epicSlug }
  const unarchiveAvailable = capabilities?.['unarchive-epic']?.available ?? false
  const statusActionAvailable = epic.status === 'archived' ? unarchiveAvailable : true

  function handleToggleStatus(currentStatus: string): void {
    if (!statusActionAvailable) return
    const nextStatus = currentStatus === 'archived' ? 'active' : 'archived'
    void updateEpicStatus(epicSlug, nextStatus)
      .then(() => toastCliSuccess(nextStatus === 'archived' ? `Epic archived — ${epicSlug}` : `Epic unarchived — ${epicSlug}`))
      .catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleNewQuest(): void {
    void sendBot({
      agentType: 'planner',
      attachment,
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` create quest in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleNewFeature(): void {
    void sendBot({
      agentType: 'planner',
      attachment,
      intent: { kind: 'workflow', workflow: 'planner', taskSuffix: ` create feature in epic: ${epicSlug}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  async function handleConfirmDelete(): Promise<void> {
    try {
      await deleteEpic(epicSlug)
      toastCliSuccess(`Epic deleted — ${epicSlug}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    } finally {
      setConfirmDelete(false)
    }
  }

  const quests = epic.quests
  const features = epic.features
  const roadmapCount = (roadmaps.data ?? []).filter((entry) => entry.epic === epicSlug).length
  const questsComplete = quests.filter((quest) => quest.status === 'complete').length
  const activeFeatures = features.filter((feature) => feature.status !== 'executed')
  const executedFeatures = features.filter((feature) => feature.status === 'executed')
  const activeFeaturesView: EpicFeaturesView = featuresView ?? 'active'
  const visibleFeatures = activeFeaturesView === 'executed' ? executedFeatures : activeFeatures
  const activeTab: EpicDetailTab = tab ?? 'features'

  const featuresViewOptions: ViewToggleOption[] = [
    { value: 'active', label: 'Active', count: activeFeatures.length },
    { value: 'executed', label: 'Executed', count: executedFeatures.length }
  ]

  return (
    <div className="cfab-epic-detail">
      <div className="cfab-page-header">
        <button type="button" className="cfab-back-link" onClick={() => openPlanningBoardPanel()}>
          <ArrowLeft size={14} aria-hidden="true" /> Back to Planning
        </button>

        <div className="cfab-page-header__title-row">
          <Mountain size={22} className="cfab-page-header__title-icon" aria-hidden="true" />
          <h1 className="cfab-page-header__title">{epic.name}</h1>
          <div className="cfab-page-header__actions">
            <BotFaces bots={bots} size={30} most={6} work={{ kind: 'epic', epic: epicSlug }} />
            {bots.length > 0 && <span className="cfab-page-header__bots">{botsHere(bots.length)}</span>}
            <button
              type="button"
              className="cfab-action-button cfab-action-button--emerald"
              onClick={handleNewQuest}
              disabled={statusPending}
            >
              <Zap size={13} aria-hidden="true" /> Create Quest
            </button>
            <button
              type="button"
              className="cfab-action-button cfab-action-button--emerald"
              onClick={handleNewFeature}
              disabled={statusPending}
            >
              <Zap size={13} aria-hidden="true" /> Create Feature
            </button>
            <button
              type="button"
              className="cfab-action-button cfab-action-button--red"
              disabled={whyNoDelete !== null || deletePending}
              title={whyNoDelete ?? 'Delete this epic'}
              onClick={() => setConfirmDelete(true)}
            >
              <Trash2 size={13} aria-hidden="true" /> Delete
            </button>
            <span title={statusActionAvailable ? undefined : 'Unarchive — CLI verb not yet available'}>
              <StatusBadge
                status={epic.status}
                type="epic"
                clickable={statusActionAvailable}
                onClick={statusActionAvailable ? () => handleToggleStatus(epic.status) : undefined}
              />
            </span>
          </div>
        </div>

        <div className="cfab-page-header__meta">
          <span className="cfab-page-header__meta-item">
            <Compass size={14} aria-hidden="true" />
            {questsComplete}/{quests.length} quests
          </span>
          <span className="cfab-page-header__meta-item">
            <Lightbulb size={14} aria-hidden="true" />
            {activeFeatures.length} active / {executedFeatures.length} executed
          </span>
          {epic.related_projects.map((projectId) => (
            <span key={projectId} className="cfab-planning-pill">
              {projectId}
            </span>
          ))}
        </div>
        <EarlierBots work={{ kind: 'epic', epic: epicSlug }} />
      </div>

      <RoadmapStrip epicSlug={epicSlug} roadmaps={roadmaps} onOpenEntity={onOpenEntity} />

      <Tabs value={activeTab} onChange={(value) => onTabChange(value as EpicDetailTab)} className="cfab-epic-detail__tabs">
        <TabsList>
          <Tab value="overview">Overview</Tab>
          <Tab value="quests">Quests ({quests.length})</Tab>
          <Tab value="features">Features ({features.length})</Tab>
        </TabsList>

        <TabPanel value="overview" className="cfab-epic-detail__panel">
          {epic.description ? (
            <MarkdownViewer content={epic.description} path={epicDescriptionFilePath(epicSlug)} onOpenEntity={onOpenEntity} />
          ) : (
            <EmptyState icon={FileQuestion} message="No description documented" />
          )}
        </TabPanel>

        <TabPanel value="quests" className="cfab-epic-detail__panel">
          {quests.length === 0 ? (
            <EmptyState icon={Compass} message="No quests yet" hint="Create one from the toolbar above." />
          ) : (
            <div className="cfab-quest-grid">
              {quests.map((quest) => (
                <QuestCard key={quest.slug} epicSlug={epicSlug} quest={quest} onOpenEntity={onOpenEntity} />
              ))}
            </div>
          )}
        </TabPanel>

        <TabPanel value="features" className="cfab-epic-detail__panel">
          <div className="cfab-epic-detail__features-toolbar">
            <ViewToggle
              value={activeFeaturesView}
              onChange={(value) => onFeaturesViewChange(value as EpicFeaturesView)}
              options={featuresViewOptions}
            />
          </div>
          {visibleFeatures.length === 0 ? (
            <EmptyState
              icon={Lightbulb}
              message={activeFeaturesView === 'executed' ? 'No executed features yet' : 'All features have been executed'}
              hint={
                activeFeaturesView === 'executed'
                  ? 'Features will appear here once they are executed.'
                  : features.length === 0
                    ? 'Features will appear here when created.'
                    : 'Switch to the Executed view to see completed work.'
              }
            />
          ) : (
            <div className="cfab-feature-grid">
              {visibleFeatures.map((feature) => (
                <FeatureCard key={feature.slug} epicSlug={epicSlug} feature={feature} onOpenEntity={onOpenEntity} />
              ))}
            </div>
          )}
        </TabPanel>
      </Tabs>

      <ConfirmDialog
        isOpen={confirmDelete}
        isPending={deletePending}
        title={`Delete ${epic.name}?`}
        message={['This cannot be undone. The store refuses if the epic still has quests or features.', roadmapDeleteNote(roadmapCount)].filter(Boolean).join(' ')}
        confirmLabel="Delete"
        variant="destructive"
        onConfirm={() => void handleConfirmDelete()}
        onClose={() => setConfirmDelete(false)}
      />
    </div>
  )
}

export default EpicDetail
