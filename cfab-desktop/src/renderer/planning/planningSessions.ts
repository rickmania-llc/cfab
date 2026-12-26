// Shared session/epic-slug helpers (RD d11-planning-panels severance items
// 2/7; consumed by R1's EpicRow, R2's EpicList/EpicCard, and R4's
// AttachedSessionsStrip). The retired predicate this replaces is
// `useAgentSessions()` (`GET /agents/sessions`, polling) filtered by
// `session.workflow_meta?.epic_slug === epicSlug && ACTIVE_STATUSES.has(
// session.status)` with `ACTIVE_STATUSES = {running, streaming, pending}`.
// The desktop replacement filters `sessions.list()` on the epic-slug
// equivalent D:6 already derives onto `SessionInfo.epicSlug` (plan pin 4;
// resolves ui-port OQ7 -- no attachment-ref parsing needed here) plus a
// live-session predicate: `state !== 'exited'` (mirrors `AgentsNavigator`'s
// own `liveSessions` filter -- D:6 never garbage-collects a `SessionInfo`,
// so an `exited` session is not "running" for this indicator's purposes,
// even though it is still present in `sessions.list()`).
import type { SessionInfo } from '../../shared/ipc'

export function isLiveSession(session: SessionInfo): boolean {
  return session.state !== 'exited'
}

/** Every live session attached to `epicSlug` (the equivalent of the retired `useRunningAgentsForEpic` self-fetch, R2). */
export function sessionsForEpic(sessions: readonly SessionInfo[], epicSlug: string): SessionInfo[] {
  return sessions.filter((session) => isLiveSession(session) && session.epicSlug === epicSlug)
}

/** Every live session attached to one roadmap; these also count toward the epic through `epicSlug`. */
export function sessionsForRoadmap(sessions: readonly SessionInfo[], epicSlug: string, slug: string): SessionInfo[] {
  const ref = `${epicSlug}/${slug}`
  return sessions.filter((session) => isLiveSession(session) && session.attachment?.type === 'roadmap' && session.attachment.ref === ref)
}

/** The live running-agent count for one epic (EpicRow's pulsing indicator, EpicCard's dual-mode `runningCount`). */
export function runningCountForEpic(sessions: readonly SessionInfo[], epicSlug: string): number {
  return sessionsForEpic(sessions, epicSlug).length
}

/**
 * The shared running-count map (R2's `EpicList.tsx` `runningCountByEpic`,
 * fed into the ported `sortEpics` injected-param seam) -- built once per
 * `sessions.list()` read rather than re-filtering per epic.
 */
export function runningCountByEpic(sessions: readonly SessionInfo[]): Map<string, number> {
  const counts = new Map<string, number>()
  for (const session of sessions) {
    if (!isLiveSession(session) || !session.epicSlug) continue
    counts.set(session.epicSlug, (counts.get(session.epicSlug) ?? 0) + 1)
  }
  return counts
}
