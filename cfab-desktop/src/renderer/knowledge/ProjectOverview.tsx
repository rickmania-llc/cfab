// A project's page. The panel host holds the tab and the selected system and saves them in the panel params, so a
// `system` ref can re-point an open page and the view is restored on reload.
// The tabs need their `__tabs` and `__panel` classes: without them tall content is clipped with no scrollbar.
import { useState } from 'react'
import { CheckCircle, Copy, Cpu, FileText, Folder, FolderSearch, GitBranch, Layers, Map as MapIcon, Waypoints, XCircle } from 'lucide-react'
import type { EntityRef } from '../../shared/entity'
import type { ProjectTab } from '../../shared/backlog/backlogView'
import { counted, rowNumber } from '../../shared/backlog/backlogText'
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
import { BotChips } from '../bots/BotChips'
import { EarlierBots } from '../bots/EarlierBots'
import { useBotsOn, useIsBeingUpdated } from '../planning/planningSessions'
import { useSendBot } from '../bots/useSendBot'
import { useCliCapabilities } from '../hooks/useCliCapabilities'
import { StalenessPanel } from './StalenessPanel'
import { OverviewTab } from './tabs/OverviewTab'
import { TechStackTab } from './tabs/TechStackTab'
import { SystemsTab } from './tabs/SystemsTab'
import { TestConfigTab } from './tabs/TestConfigTab'
import { BacklogTab } from '../backlog/BacklogTab'
import { useBacklogCounts } from '../backlog/useBacklog'
import { CodeMapViewer } from './CodeMapViewer'
import { openKnowledgeBoardPanel, openKnowledgeGraphPanel, openProjectSourceRoot } from '../workbench/openEntity'
import { indexLaunchArgs } from '../../shared/projectIndexState'
import './projectOverview.css'

const OVERRIDE_VERB = 'config override set'

export type ProjectOverviewTabKey = ProjectTab

export interface ProjectOverviewProps {
  projectId: string
  tab: ProjectOverviewTabKey
  onTabChange: (tab: ProjectOverviewTabKey) => void
  systemSlug: string | null
  onSystemSlugChange: (slug: string | null) => void
  backlogItem: string | null
  onBacklogItemChange: (item: string | null) => void
  backlogProposal: string | null
  onBacklogProposalChange: (proposal: string | null) => void
  onOpenEntity: (ref: EntityRef) => void
}

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export function ProjectOverview({
  projectId, tab, onTabChange, systemSlug, onSystemSlugChange, backlogItem, onBacklogItemChange, backlogProposal, onBacklogProposalChange, onOpenEntity
}: ProjectOverviewProps) {
  const { data: project, isLoading, refetch } = useProject(projectId)
  const { data: projectsResponse } = useProjects()
  const { data: staleness, isLoading: stalenessLoading } = useStaleness(projectId)
  const isUpdating = useIsBeingUpdated(projectId)
  const { data: counts } = useBacklogCounts()
  const open = rowNumber(counts?.find((each) => each.project_id === projectId))
  const bots = useBotsOn({ kind: 'project', project: projectId })
  const sendBot = useSendBot()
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

  async function handleCopyPath(): Promise<void> {
    const resolvedPath = project?.resolvedPath ?? ''
    try {
      await navigator.clipboard.writeText(resolvedPath)
      toast(`Copied — ${resolvedPath}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    }
  }

  // The override lives outside the store, so no watcher event follows it: refresh by hand.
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
    void sendBot({
      agentType: 'knowledge',
      attachment: { type: 'project', ref: projectId },
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ` explore systems in project: ${projectId}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleUpdateKnowledge(): void {
    void sendBot({
      agentType: 'knowledge',
      attachment: { type: 'project', ref: projectId },
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: ` update project: ${projectId}` }
    }).catch((err: unknown) => toastCliError({ message: toMessage(err) }))
  }

  function handleIndexProject(): void {
    void sendBot(indexLaunchArgs(projectId, project?.resolvedPath ?? null, project?.pathExists ?? false)).catch(
      (err: unknown) => toastCliError({ message: toMessage(err) })
    )
  }

  return (
    <div className="cfab-project-overview">
      {/* `.cfab-page-header*` comes from planning.css, which is always in the bundle. */}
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
        <BotChips bots={bots} work={{ kind: 'project', project: projectId }} />
        <EarlierBots work={{ kind: 'project', project: projectId }} />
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
          <Tab value="backlog" label={`Backlog, ${open ? open.label : counted(0, 'open item')}`}>Backlog {open && <span className="cfab-backlog-count">{open.count}</span>}</Tab>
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
        <TabPanel value="backlog" className="cfab-project-overview__panel cfab-project-overview__panel--flush">
          <BacklogTab
            key={projectId}
            project={projectId}
            root={project.pathExists ? project.resolvedPath : null}
            item={backlogItem}
            onItemChange={onBacklogItemChange}
            proposal={backlogProposal}
            onProposalChange={onBacklogProposalChange}
            onOpenEntity={onOpenEntity}
          />
        </TabPanel>
      </Tabs>
    </div>
  )
}

export default ProjectOverview
