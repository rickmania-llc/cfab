// Epics with a running agent come first, then by most unexecuted features, features, quests, and name.
import type { EpicSummary } from '../../shared/types/planning'

export function sortEpics(
  epics: readonly EpicSummary[],
  runningCountByEpic: ReadonlyMap<string, number>
): EpicSummary[] {
  return [...epics].sort((a, b) => {
    const aRunning = runningCountByEpic.get(a.slug) ?? 0
    const bRunning = runningCountByEpic.get(b.slug) ?? 0
    if ((aRunning > 0) !== (bRunning > 0)) return aRunning > 0 ? -1 : 1

    const aUnexecuted = a.feature_count - a.feature_executed
    const bUnexecuted = b.feature_count - b.feature_executed
    if (aUnexecuted !== bUnexecuted) return bUnexecuted - aUnexecuted

    if (a.feature_count !== b.feature_count) return b.feature_count - a.feature_count
    if (a.quest_count !== b.quest_count) return b.quest_count - a.quest_count

    return a.name.localeCompare(b.name)
  })
}
