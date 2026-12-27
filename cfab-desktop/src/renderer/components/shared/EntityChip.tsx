// A small pill with a type icon and a name. The caller decides what opening it does.
import type { KeyboardEvent } from 'react'
import {
  Compass,
  Cpu,
  Factory,
  FileCode,
  FileText,
  Folder,
  Lightbulb,
  Link2,
  ListChecks,
  Map as MapIcon,
  Mountain,
  Route,
  type LucideIcon
} from 'lucide-react'
import { resolveEntityRef } from '../../../shared/resolveEntityRef'
import type { EntityRef, EntityType } from '../../../shared/entity'
import { cx } from './classNames'

/** A quest's documents share its icon. */
const ENTITY_ICONS: Record<EntityType, LucideIcon> = {
  epic: Mountain,
  quest: Compass,
  grail: Compass,
  shard: Compass,
  feature: Lightbulb,
  rd: FileText,
  plan: ListChecks,
  report: Factory,
  project: Folder,
  system: Cpu,
  integration: Link2,
  'code-map-node': MapIcon,
  // A run and its files read the same visually.
  run: Factory,
  'factory-report': Factory,
  'run-artifact': Factory,
  diff: FileCode,
  // Not Map: that is the code-map node's icon, and two kinds must not share one.
  roadmap: Route
}

/** The ref's most specific slug. */
function defaultLabel(entityRef: EntityRef): string {
  switch (entityRef.entityType) {
    case 'epic':
      return entityRef.ref.epic
    case 'quest':
    case 'grail':
      return entityRef.ref.quest
    case 'shard':
      return entityRef.ref.shard
    case 'feature':
      return entityRef.ref.feature
    case 'rd':
      return entityRef.ref.rd
    case 'plan':
      return entityRef.ref.plan
    case 'report':
      return `${entityRef.ref.reportType} (${entityRef.ref.run})`
    case 'project':
      return entityRef.ref.project
    case 'system':
      return entityRef.ref.slug
    case 'integration':
      return entityRef.ref.slug
    case 'code-map-node':
      return entityRef.ref.path || entityRef.ref.project
    case 'run':
      return entityRef.ref.run
    case 'factory-report':
      return `${entityRef.ref.reportType} (${entityRef.ref.run})`
    case 'diff':
      return entityRef.ref.runRef ? `Diff (${entityRef.ref.runRef})` : 'Diff'
    case 'run-artifact':
      return `${entityRef.ref.name} (${entityRef.ref.run})`
    case 'roadmap':
      return entityRef.ref.doc ?? entityRef.ref.item ?? entityRef.ref.roadmap
    default:
      return ''
  }
}

/** The hover breadcrumb, built from the ref alone. */
function breadcrumbParts(entityRef: EntityRef): string[] {
  switch (entityRef.entityType) {
    case 'epic':
      return [entityRef.ref.epic]
    case 'quest':
    case 'grail':
      return [entityRef.ref.epic, entityRef.ref.quest]
    case 'shard':
      return [entityRef.ref.epic, entityRef.ref.quest, entityRef.ref.shard]
    case 'feature':
      return [entityRef.ref.epic, entityRef.ref.feature]
    case 'rd':
      return [entityRef.ref.epic, entityRef.ref.feature, entityRef.ref.rd]
    case 'plan':
      return [entityRef.ref.epic, entityRef.ref.feature, entityRef.ref.plan]
    case 'report':
      return [entityRef.ref.epic, entityRef.ref.feature, entityRef.ref.run]
    case 'project':
      return [entityRef.ref.project]
    case 'system':
      return [entityRef.ref.project, entityRef.ref.slug]
    case 'integration':
      return [entityRef.ref.slug]
    case 'code-map-node':
      return entityRef.ref.path ? [entityRef.ref.project, ...entityRef.ref.path.split('/')] : [entityRef.ref.project]
    case 'run':
      return [entityRef.ref.run]
    case 'factory-report':
      return [entityRef.ref.run]
    case 'diff':
      return entityRef.ref.runRef ? [entityRef.ref.runRef] : []
    case 'run-artifact':
      return entityRef.ref.mirror
        ? [entityRef.ref.mirror.epic, entityRef.ref.mirror.feature, entityRef.ref.run, entityRef.ref.name]
        : [entityRef.ref.run, entityRef.ref.name]
    case 'roadmap':
      return [entityRef.ref.epic, entityRef.ref.roadmap, entityRef.ref.doc ?? entityRef.ref.item ?? ''].filter(Boolean)
    default:
      return []
  }
}

export interface EntityChipProps {
  /** An `EntityRef`, or a store-relative path to resolve; a path that does not resolve renders nothing. */
  target: EntityRef | string
  onOpenEntity: (ref: EntityRef) => void
  /** Overrides the ref-derived default display name. */
  label?: string
  /** Shown in the hover tooltip when given. */
  status?: string
  className?: string
}

export function EntityChip({ target, onOpenEntity, label, status, className }: EntityChipProps) {
  const entityRef = typeof target === 'string' ? resolveEntityRef(target) : target

  if (!entityRef) return null

  const Icon = ENTITY_ICONS[entityRef.entityType]
  const displayLabel = label ?? defaultLabel(entityRef)
  const breadcrumb = breadcrumbParts(entityRef).join(' › ')

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>): void {
    // The button handles Enter/Space itself; this keeps a surrounding list from acting on them too.
    if (event.key === 'Enter' || event.key === ' ') event.stopPropagation()
  }

  return (
    <button
      type="button"
      className={cx('cfab-chip', className)}
      onClick={() => onOpenEntity(entityRef)}
      onKeyDown={handleKeyDown}
    >
      <Icon size={12} className="cfab-chip__icon" aria-hidden="true" />
      <span className="cfab-chip__label">{displayLabel}</span>
      <span className="cfab-chip__tooltip" role="tooltip">
        <span className="cfab-chip__breadcrumb">{breadcrumb}</span>
        {status && <span className="cfab-chip__status">{status}</span>}
      </span>
    </button>
  )
}

export default EntityChip
