// What the command palette's Entities section can offer besides runs: planning entities and indexed knowledge documents.
import type { EntityRef } from './entity'
import { resolveEntityRef } from './resolveEntityRef'
import { KNOWLEDGE_DIRNAME } from './storePaths'
import type { QueryResultItem } from './types/cli'
import type { Epic } from './types/planning'

export interface PaletteEntity {
  id: string
  label: string
  breadcrumb: string
  ref: EntityRef
}

/** Read from the store itself: the search index learns of planning entities only when it is rebuilt. */
export function planningEntities(epics: readonly Epic[], query: string): PaletteEntity[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  if (words.length === 0) return []
  const matches = (entity: { slug: string; name: string }): boolean => {
    const text = `${entity.slug} ${entity.name}`.toLowerCase()
    return words.every((word) => text.includes(word))
  }
  return epics.flatMap((epic): PaletteEntity[] => [
    ...[epic].filter(matches).map(({ slug, name }): PaletteEntity => ({
      id: `epic:${slug}`, label: name, breadcrumb: 'epic', ref: { entityType: 'epic', ref: { epic: slug } }
    })),
    ...epic.features.filter(matches).map(({ slug, name }): PaletteEntity => ({
      id: `feature:${epic.slug}/${slug}`,
      label: name,
      breadcrumb: `${epic.name} › feature`,
      ref: { entityType: 'feature', ref: { epic: epic.slug, feature: slug } }
    })),
    ...epic.quests.filter(matches).map(({ slug, name }): PaletteEntity => ({
      id: `quest:${epic.slug}/${slug}`,
      label: name,
      breadcrumb: `${epic.name} › quest`,
      ref: { entityType: 'quest', ref: { epic: epic.slug, quest: slug } }
    }))
  ])
}

const MOST_KNOWLEDGE_ROWS = 20

/** Asked of the index: its short planning rows rank high, and the default number could hold nothing else. */
export const KNOWLEDGE_QUERY_LIMIT = 200

/** The index names a document by its path below `knowledge/`. Its planning rows are left to `planningEntities`. */
export function knowledgeEntities(results: readonly QueryResultItem[]): PaletteEntity[] {
  return results.flatMap((item): PaletteEntity[] => {
    const ref = item.entity_type ? null : resolveEntityRef(`${KNOWLEDGE_DIRNAME}/${item.path}`)
    if (!ref) return []
    return [{ id: `entity:${item.path}`, label: item.title, breadcrumb: [item.project_id, item.doc_type].filter(Boolean).join(' › '), ref }]
  }).slice(0, MOST_KNOWLEDGE_ROWS)
}
