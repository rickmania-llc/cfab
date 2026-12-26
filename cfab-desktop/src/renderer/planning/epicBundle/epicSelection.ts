// Which quests an epic export carries for the ticked features and quests: the desktop copy of the CLI's closure.
import type { EpicSelectionData } from '../../../shared/types/planning'

export interface EpicSelection {
  /** Ticked and required quests, in epic order. */
  exportQuests: string[]
  /** Required quests the user did not tick, in epic order. */
  addedQuests: string[]
  /** Each required quest and the ticked features that need it. */
  locked: Map<string, string[]>
  /** Quests a ticked feature needs that the epic does not list. */
  missingQuests: { feature: string; quests: string[] }[]
  /** Each ticked feature's dependencies on features that are not ticked. */
  unselectedDependencies: Map<string, string[]>
}

export function epicSelection(
  data: EpicSelectionData,
  tickedFeatures: ReadonlySet<string>,
  tickedQuests: ReadonlySet<string>
): EpicSelection {
  const known = new Set(data.quests.map((quest) => quest.slug))
  const locked = new Map<string, string[]>()
  const missingQuests: EpicSelection['missingQuests'] = []
  const unselectedDependencies = new Map<string, string[]>()
  for (const feature of data.features) {
    if (!tickedFeatures.has(feature.slug)) continue
    const missing: string[] = []
    for (const quest of new Set(feature.quest_refs)) {
      if (!known.has(quest)) missing.push(quest)
      else locked.set(quest, [...(locked.get(quest) ?? []), feature.slug])
    }
    if (missing.length > 0) missingQuests.push({ feature: feature.slug, quests: missing })
    const unselected = [...new Set(feature.depends_on)].filter((slug) => !tickedFeatures.has(slug))
    if (unselected.length > 0) unselectedDependencies.set(feature.slug, unselected)
  }
  const ordered = data.quests.map((quest) => quest.slug)
  return {
    exportQuests: ordered.filter((slug) => tickedQuests.has(slug) || locked.has(slug)),
    addedQuests: ordered.filter((slug) => locked.has(slug) && !tickedQuests.has(slug)),
    locked,
    missingQuests,
    unselectedDependencies
  }
}
