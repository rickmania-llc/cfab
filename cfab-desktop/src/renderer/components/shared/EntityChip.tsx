// EntityChip (RD d8-shared-primitives R3, catalog 3.7; NEW -- no direct
// port). A small inline pill: a type icon + the entity name. Used in
// activity-feed sentences (D:14), MarkdownViewer link resolution (R5),
// session metadata (D:9/D:15), and cross-link rows (every Wave 3 panel).
//
// Accepts either an already-resolved `EntityRef` or a raw cfab-dir-
// relative store path -- given a path, it resolves through the R4
// `resolveEntityRef` pure function. A path that resolves to `null` renders
// nothing (inert) rather than a broken chip (R3 acceptance).
//
// Router-free (handoff D9; grail Severance item 3): the chip does not know
// how to open a tab -- it only invokes the injected `onOpenEntity(ref)`
// prop; the consuming panel wires that to Dockview `openTab(entityRef)`.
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

/**
 * The icon vocabulary (catalog preamble): Mountain=epic, Compass=quest,
 * Lightbulb=feature, FileText=RD/document, ListChecks=plan, Factory=run.
 * `grail`/`shard` are quest-family artifacts and share Compass; `project`/
 * `system`/`integration`/`code-map-node` (the RD's "plus project /
 * integration / code-map-node icons", left to this feature's own pick)
 * get Folder/Cpu/Link2/Map respectively -- a literal, obvious fit for each.
 */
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

/** The ref's own most-specific slug, as a sensible default display name when the consumer doesn't supply a friendlier `label`. */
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

/** The hover breadcrumb (catalog 3.7, e.g. `atlas-portal › checkout-v2 › cart-sync`) -- derives purely from the ref's own ancestor fields, never a store read. */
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
  /** Either an already-resolved `EntityRef` (R4) or a cfab-dir-relative store path to resolve through it. */
  target: EntityRef | string
  /** Invoked with the resolved ref on click/Enter/Space -- the chip never opens a tab itself (handoff D9). */
  onOpenEntity: (ref: EntityRef) => void
  /** Overrides the ref-derived default display name. */
  label?: string
  /**
   * The entity's status, for the hover tooltip (catalog 3.7). Injectable by
   * the consumer (a light store lookup) -- omitted entirely renders the
   * breadcrumb alone (degrade gracefully, R3).
   */
  status?: string
  className?: string
}

export function EntityChip({ target, onOpenEntity, label, status, className }: EntityChipProps) {
  const entityRef = typeof target === 'string' ? resolveEntityRef(target) : target

  // An unresolvable path renders inert -- never a broken chip (R3 acceptance).
  if (!entityRef) return null

  const Icon = ENTITY_ICONS[entityRef.entityType]
  const displayLabel = label ?? defaultLabel(entityRef)
  const breadcrumb = breadcrumbParts(entityRef).join(' › ')

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>): void {
    // Native <button> already activates on Enter/Space; this only stops the
    // keystroke from bubbling to a host list/tree that also binds arrow/enter.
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
