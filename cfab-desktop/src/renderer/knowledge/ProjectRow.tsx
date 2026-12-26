// ProjectRow (RD d10-knowledge-panels R1 -- the MOD of `ProjectCard`'s
// content model collapsing to a tree row). Level 1 of the three-level
// `ProjectTree`: status dot + name + `StalenessBadge`, expanding into
// Level 2 sections (Systems/Integrations) -> Level 3 entries. Every row/entry opens its center document via the
// standardized `onOpenEntity` (R7); the row's context menu is the R1
// Open/Open Code Map/Re-index/Archive set.
import { useState, type MouseEvent as ReactMouseEvent } from 'react'
import {
  Archive,
  ChevronDown,
  ChevronRight,
  Folder,
  Layers,
  Link2,
  Map as MapIcon
} from 'lucide-react'
import type { Integration, ProjectSummary } from '../../shared/types/knowledge'
import type { EntityRef } from '../../shared/entity'
import type { SessionInfo } from '../../shared/ipc'
import type { VerbCapabilityMap } from '../../shared/types/cli'
import { ContextMenu, type ContextMenuItem, ConfirmDialog } from '../components/shared'
import { statusConfig } from '../components/shared/StatusBadge'
import { cx } from '../components/shared/classNames'
import { useProject } from './hooks/useKnowledge'
import { useStaleness } from './hooks/useKnowledge'
import { StalenessBadge } from './StalenessBadge'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { indexLaunchArgs, isNotIndexed } from '../../shared/projectIndexState'
import './knowledge.css'

/** D:10-owned display constant -- the archive verb's conceptual name, matched against `cli.capabilities()`'s map. Not a `CliMutateVerb` (D:5's `VERB_MAP` carries no entry for it today, see the R1 Archive Notes) -- this string is used ONLY as a capability-map lookup key, never passed to `cli.mutate`. */
const ARCHIVE_PROJECT_VERB = 'archive-project'

function statusDotColor(status: string): string {
  return statusConfig[status]?.color ?? 'var(--cfab-status-neutral)'
}

interface ContextMenuState {
  x: number
  y: number
}

export interface ProjectRowProps {
  project: ProjectSummary
  integrations: readonly Integration[]
  sessions: readonly SessionInfo[]
  capabilities: VerbCapabilityMap | null
  onOpenEntity: (ref: EntityRef) => void
}

export function ProjectRow({ project, integrations, sessions, capabilities, onOpenEntity }: ProjectRowProps) {
  const [expanded, setExpanded] = useState(false)
  const [menu, setMenu] = useState<ContextMenuState | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<string | null>(null)
  const { data: detail } = useProject(project.id)
  const { data: staleness, isLoading: stalenessLoading } = useStaleness(project.id)
  const openTerminal = useOpenTerminal()

  const projectIntegrations = integrations.filter((integration) => integration.projects.includes(project.id))
  const isReindexing = sessions.some(
    (session) =>
      session.agentType === 'knowledge' &&
      session.state !== 'exited' &&
      session.attachment?.type === 'project' &&
      session.attachment.ref === project.id
  )
  const archiveAvailable = capabilities?.[ARCHIVE_PROJECT_VERB]?.available ?? false

  function handleContextMenu(event: ReactMouseEvent): void {
    event.preventDefault()
    setMenu({ x: event.clientX, y: event.clientY })
  }

  function handleOpen(): void {
    onOpenEntity({ entityType: 'project', ref: { project: project.id } })
  }

  function handleOpenCodeMap(): void {
    onOpenEntity({ entityType: 'code-map-node', ref: { project: project.id, path: '' } })
  }

  function handleIndex(): void {
    void openTerminal(indexLaunchArgs(project.id, detail?.resolvedPath ?? null, detail?.pathExists ?? false))
  }

  function handleReindex(): void {
    void openTerminal({
      agentType: 'knowledge',
      attachment: { type: 'project', ref: project.id },
      intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: '' }
    })
  }

  function handleConfirmArchive(): void {
    // Unreachable today -- the Archive menu item stays `disabled` while
    // `archiveAvailable` is false (D:5's `VERB_MAP` carries no
    // `archive-project` entry, and `CliMutateVerb` has no matching literal
    // to call `cli.mutate` with -- a blocking D:1/D:5 gap, not a D:10
    // workaround, see the R1 Archive Notes). Once D:1 ships the verb AND
    // D:5 adds the matching `VERB_MAP`/`CliMutateArgsMap` entry, this wires
    // to `cli.mutate('archive-project', { project: project.id })`.
    setArchiveTarget(null)
  }

  const menuItems: ContextMenuItem[] = [
    { label: 'Open', action: handleOpen },
    { label: 'Open Code Map', icon: MapIcon, action: handleOpenCodeMap },
    isNotIndexed(project.status)
      ? { label: 'Index', action: handleIndex, disabled: isReindexing, tooltip: isReindexing ? 'Already indexing' : undefined }
      : { label: 'Re-index', action: handleReindex, disabled: isReindexing, tooltip: isReindexing ? 'Already re-indexing' : undefined },
    {
      label: 'Archive',
      icon: Archive,
      destructive: true,
      disabled: !archiveAvailable,
      tooltip: archiveAvailable ? undefined : 'Archive — CLI verb not yet available',
      action: () => setArchiveTarget(project.id)
    }
  ]

  const systems = detail?.systems ?? []

  return (
    <div className="cfab-project-row">
      {/* Web-parity click model (consistent with the planning navigator's
          epic rows): single click on the row OPENS the project (and expands
          it); only the chevron toggles expansion without opening. */}
      <button
        type="button"
        className="cfab-project-row__header"
        onClick={() => {
          setExpanded(true)
          handleOpen()
        }}
        onContextMenu={handleContextMenu}
        aria-expanded={expanded}
      >
        <span
          className="cfab-planning-row__chevron-hit"
          title={expanded ? 'Collapse' : 'Expand'}
          onClick={(event) => {
            event.stopPropagation()
            setExpanded((value) => !value)
          }}
        >
          {expanded ? <ChevronDown size={13} className="cfab-project-row__chevron" /> : <ChevronRight size={13} className="cfab-project-row__chevron" />}
        </span>
        <span className="cfab-project-row__dot" style={{ background: statusDotColor(project.status) }} aria-hidden="true" />
        <Folder size={13} className="cfab-project-row__icon" aria-hidden="true" />
        <span className="cfab-project-row__name">{project.display_name}</span>
        {isReindexing && <span className="cfab-project-row__reindexing" title="Re-index in progress">●</span>}
        <StalenessBadge staleness={staleness} isLoading={stalenessLoading} className="cfab-project-row__staleness" />
      </button>

      {expanded && (
        <div className="cfab-project-row__sections">
          <ProjectTreeSection
            icon={Layers}
            label="Systems"
            entries={systems.map((system) => ({
              key: system.slug,
              label: system.name,
              onOpen: () => onOpenEntity({ entityType: 'system', ref: { project: project.id, slug: system.slug } })
            }))}
          />
          <ProjectTreeSection
            icon={Link2}
            label="Integrations"
            entries={projectIntegrations.map((integration) => ({
              key: integration.id,
              label: integration.name,
              onOpen: () => onOpenEntity({ entityType: 'integration', ref: { slug: integration.id } })
            }))}
          />
        </div>
      )}

      {menu && (
        <ContextMenu items={menuItems} x={menu.x} y={menu.y} onClose={() => setMenu(null)} />
      )}

      <ConfirmDialog
        isOpen={archiveTarget !== null}
        isPending={false}
        title={`Archive ${project.display_name}?`}
        message="The project will be hidden from the navigator until unarchived."
        confirmLabel="Archive"
        variant="destructive"
        onConfirm={handleConfirmArchive}
        onClose={() => setArchiveTarget(null)}
      />
    </div>
  )
}

interface SectionEntry {
  key: string
  label: string
  onOpen: () => void
}

function ProjectTreeSection({
  icon: Icon,
  label,
  entries
}: {
  icon: typeof Layers
  label: string
  entries: readonly SectionEntry[]
}) {
  return (
    <div className="cfab-project-row__section">
      <div className="cfab-project-row__section-label">
        <Icon size={11} aria-hidden="true" />
        <span>{label}</span>
      </div>
      {entries.length === 0 ? (
        <div className="cfab-project-row__section-empty">None</div>
      ) : (
        entries.map((entry) => (
          <button
            key={entry.key}
            type="button"
            className={cx('cfab-project-row__entry')}
            onClick={entry.onOpen}
          >
            {entry.label}
          </button>
        ))
      )}
    </div>
  )
}

export default ProjectRow
