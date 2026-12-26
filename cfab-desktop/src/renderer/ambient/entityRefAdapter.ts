// Adapts D:4's watcher-topic `EntityRef` (`src/shared/types/topics.ts` --
// the coarse `{kind, id, parents?}` shape an `ActivityEntry`/`TopicEvent`
// carries) into D:8's `EntityRef` discriminated union
// (`src/shared/entity.ts` -- what `EntityChip`/`openEntity` actually
// consume). The two `EntityRef` names collide deliberately (see
// `entity.ts`'s own doc comment); this module is the ONE place that
// bridges them so the feed (R1) and the palette Entities group (R2) never
// each hand-roll their own mapping.
//
// D:4's shape is intentionally coarse (kind + id + optional parents) -- it
// carries no epic/feature discrimination beyond `parents[0]`, no rd/plan/
// report/system/integration-slug granularity. Every `EntityKind` this
// resolver cannot faithfully round-trip into a real `entity.ts` `EntityRef`
// (`integration`/`source-root`) either maps to the closest still-honest
// target or resolves to `null` -- never a fabricated ref that would send
// `openEntity` down a wrong-shaped case.
import type { EntityRef as TopicEntityRef } from '../../shared/types/topics'
import type { EntityRef } from '../../shared/entity'

/**
 * Resolves a topic-domain `EntityRef` into the shared `entity.ts` shape
 * `EntityChip`/`openEntity` consume, or `null` when this feature has no
 * honest target for it (an entry still renders -- see `FeedEntry.tsx` --
 * just without an inline chip/open affordance).
 */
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
      // D:4's `integration` entityRef carries only the slug -- matches
      // `entity.ts`'s own `IntegrationRef` shape exactly.
      return { entityType: 'integration', ref: { slug: ref.id } }
    case 'source-root':
      // A source-root change has no single-document target of its own;
      // the closest honest, still-openable surface is that project's
      // overview (never a fabricated code-map-node path this coarse ref
      // doesn't actually carry).
      return { entityType: 'project', ref: { project: ref.id } }
    default:
      return null
  }
}
