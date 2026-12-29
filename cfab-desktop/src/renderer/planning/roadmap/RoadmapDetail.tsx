import { useCallback, useEffect, useRef } from 'react'
import { AlertTriangle, FileQuestion, Flag, Play, RefreshCw, Route } from 'lucide-react'
import { useShallow } from 'zustand/react/shallow'
import type { EntityRef } from '../../../shared/entity'
import type { RoadmapDetailTab, RoadmapItemsFilter, RoadmapProblem, RoadmapView } from '../../../shared/types/roadmap'
import type { RoadmapDetailPanelParams } from '../../workbench/openEntity'
import { openPlanningBoardPanel } from '../../workbench/openEntity'
import { EmptyState, MarkdownSkeleton, StatusBadge, Tab, TabPanel, Tabs, TabsList } from '../../components/shared'
import { useRoadmap } from '../hooks/usePlanning'
import { BotChips } from '../../bots/BotChips'
import { EarlierBots } from '../../bots/EarlierBots'
import { useBotsStore, useSessions } from '../../bots/botsStore'
import { sessionsForRoadmap } from '../planningSessions'
import { RelativeDate } from './RelativeDate'
import { RoadmapGraph } from './RoadmapGraph'
import { RoadmapGraphControls } from './RoadmapGraphControls'
import { RoadmapDrawer } from './RoadmapDrawer'
import { WaitingOnYou } from './WaitingOnYou'
import { RoadmapItemsTable } from './RoadmapItemsTable'
import { RoadmapDocuments } from './RoadmapDocuments'
import { RoadmapLog } from './RoadmapLog'
import { useRoadmapLaunch } from './useRoadmapLaunch'
import '../planning.css'
import './roadmap.css'

export type RoadmapViewState = Omit<RoadmapDetailPanelParams, 'epic' | 'roadmap'>

const NO_LANES: readonly string[] = []
const NO_FILTER: RoadmapItemsFilter = { text: '', statuses: [], lanes: [], openAsksOnly: false }

export interface RoadmapDetailProps {
  epicSlug: string
  slug: string
  viewState: RoadmapViewState
  onViewStateChange: (patch: Partial<RoadmapViewState>) => void
  onOpenEntity: (ref: EntityRef) => void
}

function issueText(issue: RoadmapView['issues'][number]): string {
  if (issue.reason === 'missing_feature') return `${issue.item ?? 'An item'}: its linked feature no longer exists`
  if (issue.reason === 'log_unreadable') return "The session log can't be read"
  return issue.item ? `${issue.item}: ${issue.reason}` : issue.reason
}

export function ProblemsTable({ problems }: { problems: RoadmapProblem[] }) {
  return (
    <table className="cfab-roadmap-problems">
      <thead>
        <tr>
          <th>Path</th>
          <th>Reason</th>
          <th>Message</th>
        </tr>
      </thead>
      <tbody>
        {problems.map((problem, index) => (
          <tr key={`${problem.path}:${problem.reason}:${index}`}>
            <td>{problem.path || '—'}</td>
            <td>{problem.reason}</td>
            <td>{problem.message}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function RoadmapDetail({ epicSlug, slug, viewState, onViewStateChange, onOpenEntity }: RoadmapDetailProps) {
  const { read, data: view, refreshError, refetch } = useRoadmap(epicSlug, slug)
  const allBots = useSessions()
  const bots = useBotsStore(useShallow((state) => sessionsForRoadmap(state.sessions, epicSlug, slug)))
  const launch = useRoadmapLaunch()
  const continueInPlanner = (): void => launch({ kind: 'continue', epic: epicSlug, slug })
  const selectedItem = viewState.selectedItem ?? null
  const selectedGone = view !== undefined && selectedItem !== null && !view.items.some((item) => item.id === selectedItem)

  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (selectedGone) onViewStateChange({ selectedItem: null })
  }, [selectedGone, onViewStateChange])

  // Focus follows navigation so a keyboard user lands on the item they asked for.
  const navigateTo = useCallback((id: string) => {
    onViewStateChange({ selectedItem: id })
    requestAnimationFrame(() => {
      rootRef.current?.querySelector<SVGGElement>(`[data-item="${CSS.escape(id)}"]`)?.focus()
    })
  }, [onViewStateChange])

  if (!view) {
    if (!read || read.state === 'ok') return <div className="cfab-roadmap-detail"><MarkdownSkeleton /></div>
    if (read.state === 'unavailable') {
      return <EmptyState icon={Route} message="Roadmaps need a newer cfab" hint="Update cfab on this machine to see roadmaps." />
    }
    if (read.state === 'not_found') {
      return (
        <div className="cfab-roadmap-detail cfab-roadmap-detail--state">
          <EmptyState icon={FileQuestion} message="Roadmap not found" hint={`${epicSlug}/${slug} may have been deleted.`} />
          {read.availableKind === 'roadmaps' && read.available.length > 0 && (
            <div className="cfab-roadmap-detail__others">
              <span>Other roadmaps:</span>
              {read.available.map((other) => (
                <button
                  key={other}
                  type="button"
                  className="cfab-roadmap-link"
                  onClick={() => onOpenEntity({ entityType: 'roadmap', ref: { epic: epicSlug, roadmap: other } })}
                >
                  {other}
                </button>
              ))}
            </div>
          )}
        </div>
      )
    }
    if (read.state === 'invalid') {
      return (
        <div className="cfab-roadmap-detail cfab-roadmap-detail--state">
          <EmptyState
            icon={AlertTriangle}
            message="Can't read this roadmap"
            hint={`${read.problems.length} problem${read.problems.length === 1 ? '' : 's'} in ${epicSlug}/${slug}`}
            action={
              <button type="button" className="cfab-action-button cfab-action-button--emerald" onClick={continueInPlanner}>
                <Play size={13} aria-hidden="true" /> Continue in planner
              </button>
            }
          />
          <ProblemsTable problems={read.problems} />
        </div>
      )
    }
    return (
      <EmptyState
        icon={AlertTriangle}
        message={read.message}
        action={
          <button type="button" className="cfab-action-button cfab-action-button--outline" onClick={refetch}>
            <RefreshCw size={13} aria-hidden="true" /> Retry
          </button>
        }
      />
    )
  }

  const tab: RoadmapDetailTab = viewState.tab ?? 'graph'
  const counts = view.counts

  const selected = selectedItem ? view.items.find((item) => item.id === selectedItem) : undefined
  const drawer = selected && (tab === 'graph' || tab === 'items') ? (
    <RoadmapDrawer
      epicSlug={epicSlug}
      slug={slug}
      view={view}
      item={selected}
      onClose={() => onViewStateChange({ selectedItem: null })}
      onNavigate={navigateTo}
      onOpenEntity={onOpenEntity}
    />
  ) : null

  return (
    <div
      className="cfab-roadmap-detail"
      ref={rootRef}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && selectedItem) onViewStateChange({ selectedItem: null })
      }}
    >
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
          <span className="cfab-breadcrumb__current">{view.name}</span>
        </div>

        <div className="cfab-page-header__title-row">
          <Route size={22} className="cfab-page-header__title-icon" aria-hidden="true" />
          <h1 className="cfab-page-header__title">{view.name}</h1>
          <div className="cfab-page-header__actions">
            <StatusBadge status={view.status === 'archived' ? 'archived' : 'active'} />
            <button type="button" className="cfab-action-button cfab-action-button--emerald" onClick={continueInPlanner}>
              <Play size={13} aria-hidden="true" /> Continue in planner
            </button>
          </div>
        </div>

        {view.summary && <p className="cfab-page-header__summary">{view.summary}</p>}

        <div className="cfab-page-header__meta">
          <span className="cfab-page-header__meta-item">
            {counts.items} items · <Flag size={12} aria-hidden="true" /> {counts.open_asks} waiting on you · {counts.documents} documents ·
            updated <RelativeDate at={view.last_activity_at} />
          </span>
        </div>

        {view.latest_log?.summary && (
          <div className="cfab-roadmap-detail__latest">
            <span className="cfab-roadmap-ellipsis" title={view.latest_log.summary}>{view.latest_log.summary}</span>
            <RelativeDate at={view.latest_log.at} className="cfab-roadmap-muted" />
          </div>
        )}
        <BotChips bots={bots} work={{ kind: 'roadmap', epic: epicSlug, roadmap: slug }} />
        <EarlierBots work={{ kind: 'roadmap', epic: epicSlug, roadmap: slug }} />
      </div>

      {view.issues.length > 0 && (
        <div className="cfab-roadmap-banner" role="status">
          <AlertTriangle size={14} aria-hidden="true" />
          <ul>
            {view.issues.map((issue, index) => (
              <li key={`${issue.item ?? ''}:${issue.reason}:${index}`}>{issueText(issue)}</li>
            ))}
          </ul>
        </div>
      )}

      {refreshError && <div className="cfab-roadmap-refresh-error">Couldn&apos;t refresh: {refreshError}</div>}

      <Tabs value={tab} onChange={(value) => onViewStateChange({ tab: value as RoadmapDetailTab })} className="cfab-roadmap-detail__tabs">
        <TabsList>
          <Tab value="graph">Graph</Tab>
          <Tab value="items">Items ({view.items.length})</Tab>
          <Tab value="documents">Documents ({view.documents.length})</Tab>
          <Tab value="log">Log ({view.log_count})</Tab>
        </TabsList>

        <TabPanel value="graph" className="cfab-roadmap-detail__panel">
          <RoadmapGraphControls
            lanes={view.lanes}
            hiddenLanes={viewState.hiddenLanes ?? NO_LANES}
            landedCollapsed={viewState.landedCollapsed ?? false}
            onHiddenLanesChange={(hiddenLanes) => onViewStateChange({ hiddenLanes })}
            onLandedCollapsedChange={(landedCollapsed) => onViewStateChange({ landedCollapsed })}
          />
          <RoadmapGraph
            view={view}
            hiddenLanes={viewState.hiddenLanes ?? NO_LANES}
            landedCollapsed={viewState.landedCollapsed ?? false}
            selectedItem={selectedItem}
            onSelectItem={(id) => onViewStateChange({ selectedItem: id })}
            bots={allBots}
          />
          <WaitingOnYou epicSlug={epicSlug} slug={slug} view={view} onNavigate={navigateTo} />
          {drawer}
        </TabPanel>
        <TabPanel value="items" className="cfab-roadmap-detail__panel">
          <RoadmapItemsTable
            epicSlug={epicSlug}
            view={view}
            sort={viewState.itemsSort}
            filter={viewState.itemsFilter ?? NO_FILTER}
            onSortChange={(itemsSort) => onViewStateChange({ itemsSort })}
            onFilterChange={(itemsFilter) => onViewStateChange({ itemsFilter })}
            onSelectItem={(id) => onViewStateChange({ selectedItem: id })}
            onOpenEntity={onOpenEntity}
          />
          {drawer}
        </TabPanel>
        <TabPanel value="documents" className="cfab-roadmap-detail__panel">
          <RoadmapDocuments
            epicSlug={epicSlug}
            slug={slug}
            view={view}
            selectedDoc={viewState.selectedDoc ?? null}
            onSelectedDocChange={(selectedDoc) => onViewStateChange({ selectedDoc })}
            onOpenEntity={onOpenEntity}
            onContinue={continueInPlanner}
          />
        </TabPanel>
        <TabPanel value="log" className="cfab-roadmap-detail__panel">
          <RoadmapLog
            epicSlug={epicSlug}
            slug={slug}
            view={view}
            active={tab === 'log'}
            onOpenItem={(id) => onViewStateChange({ tab: 'graph', selectedItem: id })}
            onOpenDoc={(name) => onViewStateChange({ tab: 'documents', selectedDoc: name })}
          />
        </TabPanel>
      </Tabs>
    </div>
  )
}

export default RoadmapDetail
