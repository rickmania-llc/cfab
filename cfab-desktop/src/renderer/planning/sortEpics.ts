// sortEpics (RD d11-planning-panels R2 -- PORT of `cfab-ui/frontend/src/
// components/planning/sortEpics.ts`, re-implemented, never imported). Ports
// verbatim: sort (1) active-agent epics first, (2) most unexecuted features,
// (3) most total features, (4) most `quest_count`, (5) `name.localeCompare`.
// The running-agent dependency is an injected param -- this util stays pure
// (feed it the `sessions.list()`-derived `runningCountByEpic` map,
// `planningSessions.ts`, replacing the retired `useAgentSessions`).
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
