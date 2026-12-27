// Turns the watcher's coarse `{kind, id, parents?}` reference into the `entity.ts` one that `EntityChip` and
// `openEntity` take.
import type { EntityRef as TopicEntityRef } from '../../shared/types/topics'
import type { EntityRef } from '../../shared/entity'

/** Null when there is nothing faithful to open: never a made-up reference. */
export function toChipEntityRef(ref: TopicEntityRef): EntityRef | null {
  switch (ref.kind) {
    case 'epic':
      return { entityType: 'epic', ref: { epic: ref.id } }
    case 'quest': {
      const epic = ref.parents?.[0]
      if (!epic) return null
      return { entityType: 'quest', ref: { epic, quest: ref.id } }
    }
    case 'feature': {
      const epic = ref.parents?.[0]
      if (!epic) return null
      return { entityType: 'feature', ref: { epic, feature: ref.id } }
    }
    case 'roadmap': {
      const epic = ref.parents?.[0]
      if (!epic) return null
      return { entityType: 'roadmap', ref: { epic, roadmap: ref.id } }
    }
    case 'project':
      return { entityType: 'project', ref: { project: ref.id } }
    case 'run':
      return { entityType: 'run', ref: { run: ref.id } }
    case 'integration':
      return { entityType: 'integration', ref: { slug: ref.id } }
    case 'source-root':
      // A source change has no document of its own; the project's overview is the closest thing to open.
      return { entityType: 'project', ref: { project: ref.id } }
    default:
      return null
  }
}
