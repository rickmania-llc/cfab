// KnowledgeBoard -- the web-parity Knowledge cards overview (PORT of
// `cfab-ui`'s `KnowledgePage`), the surface the desktop never shipped:
// the D:10 navigator/graph pair had no analogue of the web's main
// `/knowledge` page. Header mirrors the web -- Database icon + "Projects
// (n)" + an in-place Cards ⇄ Graph ViewToggle (persisted to localStorage,
// same convention as the planning board) + "Discover Integrations" (staged
// `/cfab-knowledge` terminal, the severed form of the web's terminal
// modal) + Refresh (watcher re-scan). Cards view = the whole-card-clickable
// `ProjectCard` grid with the `IntegrationListCard` section stacked below
// (web: integrations render in cards view only); Graph view embeds the
// existing `KnowledgeGraph` in place.
import { useState } from 'react'
import { Database, Link2, RefreshCw, Search } from 'lucide-react'
import type { DockviewPanelApi } from 'dockview-react'
import type { EntityRef } from '../../shared/entity'
import { NO_PROJECTS_BOARD_HINT } from '../../shared/projectIndexState'
import { EmptyState, ViewToggle, toastCliError } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useIntegrations, useProjects } from './hooks/useKnowledge'
import { useTerminalSessions } from '../hooks/useTerminal'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { ProjectCard } from './ProjectCard'
import { IntegrationListCard } from './IntegrationListCard'
import { KnowledgeGraph } from './KnowledgeGraph'
import './knowledgeBoard.css'

export interface KnowledgeBoardProps {
  panelApi?: DockviewPanelApi
  onOpenEntity: (ref: EntityRef) => void
}

type BoardView = 'cards' | 'graph'

const VIEW_STORAGE_KEY = 'cfab-desktop-knowledge-view'

function loadStoredView(): BoardView {
  try {
    return window.localStorage.getItem(VIEW_STORAGE_KEY) === 'graph' ? 'graph' : 'cards'
  } catch {
    return 'cards'
  }
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function KnowledgeBoard({ panelApi, onOpenEntity }: KnowledgeBoardProps) {
  const [view, setView] = useState<BoardView>(loadStoredView)
  const { data: projectsResponse, isLoading } = useProjects()
  const { data: integrationsResponse } = useIntegrations()
  const { sessions } = useTerminalSessions()
  const openTerminal = useOpenTerminal()

  const projects = projectsResponse?.projects ?? []
  const integrations = integrationsResponse?.integrations ?? []

  function handleViewChange(value: string): void {
    const next: BoardView = value === 'graph' ? 'graph' : 'cards'
    setView(next)
    try {
      window.localStorage.setItem(VIEW_STORAGE_KEY, next)
    } catch {
      /* persistence is best-effort */
    }
  }

  function isProjectUpdating(projectId: string): boolean {
    return sessions.some(
      (session) =>
        session.agentType === 'knowledge' &&
        session.state !== 'exited' &&
        session.attachment?.type === 'project' &&
        session.attachment.ref === projectId
    )
  }

  function handleUpdateProject(projectId: string): void {
    void openTerminal({
      agentType: 'knowledge',
      attachment: { type: 'project', ref: projectId },
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ` update project: ${projectId}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleDiscoverIntegrations(): void {
    void openTerminal({
      agentType: 'knowledge',
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ' discover integrations' }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleDocumentIntegration(integrationId: string): void {
    void openTerminal({
      agentType: 'knowledge',
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ` document integration: ${integrationId}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleRefresh(): void {
    void window.cfab.watch.refresh()
  }

  return (
    <div className="cfab-knowledge-board">
      <div className="cfab-knowledge-board__header">
        <h2 className="cfab-knowledge-board__title">
          <Database size={16} aria-hidden="true" /> Projects ({projects.length})
        </h2>
        <button type="button" className="cfab-knowledge-board__action" onClick={handleDiscoverIntegrations}>
          <Search size={13} aria-hidden="true" /> Discover Integrations
        </button>
        <ViewToggle value={view} onChange={handleViewChange} />
        <button
          type="button"
          className="cfab-knowledge-board__action cfab-knowledge-board__action--icon"
          title="Refresh"
          aria-label="Refresh"
          onClick={handleRefresh}
        >
          <RefreshCw size={13} aria-hidden="true" />
        </button>
      </div>

      <div className={cx('cfab-knowledge-board__body', view === 'graph' && 'cfab-knowledge-board__body--graph')}>
        {view === 'graph' ? (
          <KnowledgeGraph onOpenEntity={onOpenEntity} panelApi={panelApi} />
        ) : (
          <>
            {isLoading && projects.length === 0 ? (
              <EmptyState icon={Database} message="Loading projects…" />
            ) : projects.length === 0 ? (
              <EmptyState
                icon={Database}
                message="No projects found"
                hint={NO_PROJECTS_BOARD_HINT}
              />
            ) : (
              <div className="cfab-knowledge-board__grid">
                {projects.map((project) => (
                  <ProjectCard
                    key={project.id}
                    project={project}
                    isUpdating={isProjectUpdating(project.id)}
                    onUpdate={() => handleUpdateProject(project.id)}
                    onOpenEntity={onOpenEntity}
                  />
                ))}
              </div>
            )}

            {/* Web parity: the Integrations section renders in cards view
                only, stacked below the project grid; it vanishes entirely
                when there are none (no empty state, per the web). */}
            {integrations.length > 0 && (
              <div className="cfab-knowledge-board__integrations">
                <h2 className="cfab-knowledge-board__title cfab-knowledge-board__integrations-title">
                  <Link2 size={16} aria-hidden="true" /> Integrations ({integrations.length})
                </h2>
                <div className="cfab-knowledge-board__integration-list">
                  {integrations.map((integration) => (
                    <IntegrationListCard
                      key={integration.id}
                      integration={integration}
                      onDocument={() => handleDocumentIntegration(integration.id)}
                      onOpenEntity={onOpenEntity}
                    />
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

export default KnowledgeBoard
