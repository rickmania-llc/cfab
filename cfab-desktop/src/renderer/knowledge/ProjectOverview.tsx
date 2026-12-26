// ProjectOverview PORT (RD d10-knowledge-panels R2; PORT of
// `ProjectDetailPage`'s content; web-parity rework). The `project-overview`
// center document, mirroring the web page: a page-scale header ("← Back to
// Projects" → the knowledge board, 2xl title, "Run Systems Agent" staged
// terminal action, Complete/Incomplete pill, description, and a meta row --
// mono path with copy button, branch, system/file counts) + the
// collapsible `StalenessPanel` strip + internal Tabs in the web's order:
// Overview / Tech Stack / Code Map / Systems / Test Config.
//
// Tab + system drill-down state is LIFTED to the panel host and serialized
// into Dockview params (stateless write-through, planning convention), so
// a `system` EntityRef re-points an already-open overview via
// `openDocument`'s `navigate` merge, and the view restores on reload.
//
// SCROLL FIX: the Tabs wrapper carries `__tabs` (flex:1 + min-height:0)
// and every panel `__panel` (overflow-y:auto) -- previously the bare
// `.cfab-tabs` defaults let tall content overflow the panel root with no
// scrollbar anywhere (clipped by dockview's overflow:hidden group). The
// Code Map panel uses `--flush`: `CodeMapViewer` owns its own two-pane
// scrolling and needs the definite height the fixed chain now provides.
import { useState } from 'react'
import { CheckCircle, Copy, Cpu, FileText, Folder, FolderSearch, GitBranch, Layers, Map as MapIcon, Waypoints, XCircle } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import {
  EmptyState,
  MarkdownSkeleton,
  Tab,
  TabPanel,
  Tabs,
  TabsList,
  toast,
  toastCliError
} from '../components/shared'
import { useProject, useProjects, useStaleness } from './hooks/useKnowledge'
import { useTerminalSessions } from '../hooks/useTerminal'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { StalenessPanel } from './StalenessPanel'
import { OverviewTab } from './tabs/OverviewTab'
import { TechStackTab } from './tabs/TechStackTab'
import { SystemsTab } from './tabs/SystemsTab'
import { TestConfigTab } from './tabs/TestConfigTab'
import { CodeMapViewer } from './CodeMapViewer'
import { openKnowledgeBoardPanel, openKnowledgeGraphPanel, openProjectSourceRoot } from '../workbench/openEntity'
import { indexLaunchArgs } from '../../shared/projectIndexState'
import './projectOverview.css'

const OVERRIDE_VERB = 'config override set'

export type ProjectOverviewTabKey = 'overview' | 'tech-stack' | 'code-map' | 'systems' | 'test-config'

export interface ProjectOverviewProps {
  projectId: string
  tab: ProjectOverviewTabKey
  onTabChange: (tab: ProjectOverviewTabKey) => void
  systemSlug: string | null
  onSystemSlugChange: (slug: string | null) => void
  onOpenEntity: (ref: EntityRef) => void
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function ProjectOverview({ projectId, tab, onTabChange, systemSlug, onSystemSlugChange, onOpenEntity }: ProjectOverviewProps) {
  const { data: project, isLoading, refetch } = useProject(projectId)
  // `Project` (the full-detail read) carries no `status`/`branch` summary
  // fields consistently -- cross-referencing the already-live `useProjects`
  // list (R6, no extra transport) is cheaper than a new StoreReader field.
  const { data: projectsResponse } = useProjects()
  const { data: staleness, isLoading: stalenessLoading } = useStaleness(projectId)
  const { sessions } = useTerminalSessions()
  const openTerminal = useOpenTerminal()
  const { capabilities } = useCliCapabilities()
  const canLocate = capabilities?.[OVERRIDE_VERB]?.available ?? false
  const [isLocating, setIsLocating] = useState(false)

  if (isLoading && !project) {
    return (
      <div className="cfab-project-overview cfab-project-overview--state">
        <MarkdownSkeleton />
      </div>
    )
  }

  if (!project) {
    return (
      <div className="cfab-project-overview cfab-project-overview--state">
        <EmptyState
          icon={Folder}
          message="Project not found"
          hint="It may have been archived or removed from the knowledge layer."
        />
      </div>
    )
  }

  const summary = projectsResponse?.projects.find((entry) => entry.id === projectId)
  const isComplete = project.systems.length > 0 && project.components.length > 0
  // Same busy predicate as ProjectRow's Re-index: any live knowledge
  // session attached to this project.
  const isUpdating = sessions.some(
    (session) =>
      session.agentType === 'knowledge' &&
      session.state !== 'exited' &&
      session.attachment?.type === 'project' &&
      session.attachment.ref === projectId
  )

  async function handleCopyPath(): Promise<void> {
    const resolvedPath = project?.resolvedPath ?? ''
    try {
      await navigator.clipboard.writeText(resolvedPath)
      toast(`Copied — ${resolvedPath}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    }
  }

  // The override lives in the machine-local config, outside the store, so no
  // watcher event follows it -- the manual refresh is what re-reads the page.
  async function handleLocate(): Promise<void> {
    setIsLocating(true)
    try {
      const directory = await window.cfab.cli.pickDirectory({ title: `Locate ${project?.folder || projectId}` })
      if (!directory) return
      const result = await window.cfab.cli.configSetOverride(projectId, directory)
      if (!result.ok) {
        toastCliError(result)
        return
      }
      await window.cfab.watch.refresh()
      refetch()
      toast(`${projectId} → ${directory}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    } finally {
      setIsLocating(false)
    }
  }

  const locateButton = canLocate ? (
    <button
      type="button"
      className="cfab-project-overview__locate"
      title="Choose where this project lives on this machine"
      disabled={isLocating}
      onClick={() => void handleLocate()}
    >
      <FolderSearch size={12} aria-hidden="true" /> Locate…
    </button>
  ) : null

  function handleRunSystemsAgent(): void {
    void openTerminal({
      agentType: 'knowledge',
      attachment: { type: 'project', ref: projectId },
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ` explore systems in project: ${projectId}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleUpdateKnowledge(): void {
    void openTerminal({
      agentType: 'knowledge',
      attachment: { type: 'project', ref: projectId },
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ` update project: ${projectId}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleIndexProject(): void {
    void openTerminal(indexLaunchArgs(projectId, project?.resolvedPath ?? null, project?.pathExists ?? false)).catch(
      (err: unknown) => toastCliError({ message: toMessage(err) })
    )
  }

  return (
    <div className="cfab-project-overview">
      {/* Web-parity page header (`.cfab-page-header*` -- the shared
          vocabulary in planning.css; every panel's CSS is bundled app-wide
          via panelRegistry's static imports, so cross-domain reuse is safe). */}
      <div className="cfab-page-header">
        <button type="button" className="cfab-back-link" onClick={() => openKnowledgeBoardPanel()}>
          ← Back to Projects
        </button>

        <div className="cfab-page-header__title-row">
          <h1 className="cfab-page-header__title">{project.name}</h1>
          <div className="cfab-page-header__actions">
            <button type="button" className="cfab-project-overview__agent-button" onClick={handleRunSystemsAgent}>
              <Cpu size={13} aria-hidden="true" /> Run Systems Agent
            </button>
            {isComplete ? (
              <span className="cfab-planning-pill cfab-planning-pill--green cfab-project-overview__complete-pill">
                <CheckCircle size={12} aria-hidden="true" /> Complete
              </span>
            ) : (
              <span className="cfab-planning-pill cfab-planning-pill--yellow cfab-project-overview__complete-pill">
                <XCircle size={12} aria-hidden="true" /> Incomplete
              </span>
            )}
            <div className="cfab-project-overview__toolbar">
              <button
                type="button"
                title="Open in Knowledge Graph"
                aria-label="Open in Knowledge Graph"
                onClick={() => openKnowledgeGraphPanel()}
              >
                <Waypoints size={14} />
              </button>
              <button
                type="button"
                title="Open source root in Code navigator"
                aria-label="Open source root in Code navigator"
                onClick={() => openProjectSourceRoot(projectId)}
              >
                <MapIcon size={14} />
              </button>
            </div>
          </div>
        </div>

        {project.description && <p className="cfab-page-header__summary">{project.description}</p>}

        <div className="cfab-page-header__meta">
          <span className="cfab-page-header__meta-item cfab-project-overview__path-item">
            <Folder size={14} aria-hidden="true" />
            <span className="cfab-project-overview__folder">{project.folder || projectId}</span>
            {project.resolvedPath ? (
              <>
                <span aria-hidden="true">→</span>
                <span className="cfab-project-overview__path" title={`${project.resolvedPath} (${project.pathSource})`}>
                  {project.resolvedPath}
                </span>
                <button
                  type="button"
                  className="cfab-project-overview__copy"
                  title="Copy path"
                  aria-label="Copy project path"
                  onClick={() => void handleCopyPath()}
                >
                  <Copy size={12} aria-hidden="true" />
                </button>
                {!project.pathExists && (
                  <>
                    <span className="cfab-project-overview__not-found" title="This directory no longer exists on this machine">
                      missing
                    </span>
                    {locateButton}
                  </>
                )}
              </>
            ) : (
              <>
                <span className="cfab-project-overview__not-found">not found locally</span>
                {locateButton}
              </>
            )}
          </span>
          {summary?.branch && (
            <span className="cfab-page-header__meta-item">
              <GitBranch size={14} aria-hidden="true" />
              {summary.branch}
            </span>
          )}
          <span className="cfab-page-header__meta-item">
            <Layers size={14} aria-hidden="true" />
            {project.systems.length} systems
          </span>
          <span className="cfab-page-header__meta-item">
            <FileText size={14} aria-hidden="true" />
            {project.files.length} files
          </span>
        </div>
      </div>

      <div className="cfab-project-overview__staleness">
        <StalenessPanel
          staleness={staleness}
          isLoading={stalenessLoading}
          isUpdating={isUpdating}
          onUpdate={handleUpdateKnowledge}
          onIndex={handleIndexProject}
        />
      </div>

      <Tabs
        value={tab}
        onChange={(value) => onTabChange(value as ProjectOverviewTabKey)}
        className="cfab-project-overview__tabs"
      >
        <TabsList>
          <Tab value="overview">Overview</Tab>
          <Tab value="tech-stack">Tech Stack</Tab>
          <Tab value="code-map">Code Map</Tab>
          <Tab value="systems">Systems</Tab>
          <Tab value="test-config">Test Config</Tab>
        </TabsList>
        <TabPanel value="overview" className="cfab-project-overview__panel">
          <OverviewTab projectId={projectId} onOpenEntity={onOpenEntity} />
        </TabPanel>
        <TabPanel value="tech-stack" className="cfab-project-overview__panel">
          <TechStackTab projectId={projectId} onOpenEntity={onOpenEntity} />
        </TabPanel>
        <TabPanel value="code-map" className="cfab-project-overview__panel cfab-project-overview__panel--flush">
          <CodeMapViewer projectId={projectId} onOpenEntity={onOpenEntity} />
        </TabPanel>
        <TabPanel value="systems" className="cfab-project-overview__panel">
          <SystemsTab
            projectId={projectId}
            selectedSlug={systemSlug}
            onSelectSlug={onSystemSlugChange}
            onOpenEntity={onOpenEntity}
          />
        </TabPanel>
        <TabPanel value="test-config" className="cfab-project-overview__panel">
          <TestConfigTab projectId={projectId} />
        </TabPanel>
      </Tabs>
    </div>
  )
}

export default ProjectOverview
