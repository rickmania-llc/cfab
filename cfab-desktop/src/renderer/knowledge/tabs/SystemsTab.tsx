// SystemsTab PORT (RD d10-knowledge-panels R2; web-parity rework). Mirrors
// the web `SystemsTab`: a "Systems (N)" heading over a card grid --
// whole-card-clickable SystemCards (icon tile + name + two-line description
// clamp + an Entry Points block showing the first 3 mono paths and
// "+N more" + a decorative "View Documentation →" footer) -- and an
// in-place drill-down to `SystemDetail` (Back link, header with icon tile +
// name + description, a full entry-points panel, then the system doc
// markdown). Entry points render as `EntityChip`s in the detail (the
// desktop improvement over the web's inert list -- they resolve to
// `code-map-node` refs directly, see the original R2 note). Selection is
// LIFTED to the panel host and serialized into Dockview params, so a
// `system` EntityRef can re-point an already-open overview at a specific
// system (web `?`-param equivalent) and the drill-down restores.
import { FileCode, FileQuestion, Layers, Settings2 } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { SystemInfo } from '../../../shared/types/knowledge'
import { EmptyState, EntityChip, MarkdownSkeleton, MarkdownViewer } from '../../components/shared'
import { useProject, useSystemDocument } from '../hooks/useKnowledge'
import './systemsTab.css'

const MAX_CARD_ENTRY_POINTS = 3

export interface SystemsTabProps {
  projectId: string
  selectedSlug: string | null
  onSelectSlug: (slug: string | null) => void
  onOpenEntity: (ref: EntityRef) => void
}

export function SystemsTab({ projectId, selectedSlug, onSelectSlug, onOpenEntity }: SystemsTabProps) {
  const { data: project, isLoading } = useProject(projectId)

  if (isLoading && !project) return <MarkdownSkeleton />

  const systems = project?.systems ?? []

  if (selectedSlug) {
    const systemInfo = systems.find((system) => system.slug === selectedSlug)
    return (
      <SystemDetail
        projectId={projectId}
        slug={selectedSlug}
        fallbackInfo={systemInfo}
        onOpenEntity={onOpenEntity}
        onBack={() => onSelectSlug(null)}
      />
    )
  }

  if (systems.length === 0) {
    return <EmptyState icon={Layers} message="No systems documented" hint="Run cfab system add to document one." />
  }

  return (
    <div className="cfab-systems-tab">
      <h2 className="cfab-systems-tab__heading">
        <Settings2 size={16} aria-hidden="true" /> Systems ({systems.length})
      </h2>
      <div className="cfab-systems-tab__grid">
        {systems.map((system) => (
          <SystemCard key={system.slug} system={system} onSelect={() => onSelectSlug(system.slug)} />
        ))}
      </div>
    </div>
  )
}

function SystemCard({ system, onSelect }: { system: SystemInfo; onSelect: () => void }) {
  const entryPoints = system.entry_points.slice(0, MAX_CARD_ENTRY_POINTS)
  const moreEntryPoints = system.entry_points.length - entryPoints.length

  return (
    <div
      role="button"
      tabIndex={0}
      className="cfab-system-card"
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === 'Enter') onSelect()
      }}
    >
      <div className="cfab-system-card__head">
        <span className="cfab-system-card__icon-tile">
          <Settings2 size={15} aria-hidden="true" />
        </span>
        <div className="cfab-system-card__head-text">
          <div className="cfab-system-card__name">{system.name}</div>
          {system.description && <p className="cfab-system-card__description">{system.description}</p>}
        </div>
      </div>

      {entryPoints.length > 0 && (
        <div className="cfab-system-card__entry-points">
          <div className="cfab-system-card__entry-points-label">
            <FileCode size={12} aria-hidden="true" /> Entry Points
          </div>
          {entryPoints.map((entryPoint) => (
            <div key={entryPoint} className="cfab-system-card__entry-point" title={entryPoint}>
              {entryPoint}
            </div>
          ))}
          {moreEntryPoints > 0 && <div className="cfab-system-card__entry-point-more">+{moreEntryPoints} more</div>}
        </div>
      )}

      <span className="cfab-card-view">View Documentation →</span>
    </div>
  )
}

function SystemDetail({
  projectId,
  slug,
  fallbackInfo,
  onOpenEntity,
  onBack
}: {
  projectId: string
  slug: string
  fallbackInfo: SystemInfo | undefined
  onOpenEntity: (ref: EntityRef) => void
  onBack: () => void
}) {
  const { data, isLoading } = useSystemDocument(projectId, slug)
  const entryPoints = data?.entry_points ?? fallbackInfo?.entry_points ?? []
  const name = data?.name ?? fallbackInfo?.name ?? slug
  const description = data?.description ?? fallbackInfo?.description

  return (
    <div className="cfab-system-detail">
      <button type="button" className="cfab-back-link" onClick={onBack}>
        ← Back to Systems
      </button>
      <div className="cfab-system-detail__head">
        <span className="cfab-system-card__icon-tile">
          <Settings2 size={16} aria-hidden="true" />
        </span>
        <h3 className="cfab-system-detail__name">{name}</h3>
      </div>
      {description && <p className="cfab-system-detail__description">{description}</p>}
      {entryPoints.length > 0 && (
        <div className="cfab-system-detail__entry-points">
          <div className="cfab-system-card__entry-points-label">
            <FileCode size={12} aria-hidden="true" /> Entry Points
          </div>
          <div className="cfab-system-detail__entry-point-chips">
            {entryPoints.map((entryPoint) => (
              <EntityChip
                key={entryPoint}
                target={{ entityType: 'code-map-node', ref: { project: projectId, path: entryPoint } }}
                label={entryPoint}
                onOpenEntity={onOpenEntity}
              />
            ))}
          </div>
        </div>
      )}
      {isLoading && !data ? (
        <MarkdownSkeleton />
      ) : !data?.content ? (
        <EmptyState icon={FileQuestion} message="No system document content" />
      ) : (
        <MarkdownViewer content={data.content} onOpenEntity={onOpenEntity} />
      )}
    </div>
  )
}

export default SystemsTab
