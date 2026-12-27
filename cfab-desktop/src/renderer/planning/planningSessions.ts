// Which sessions count as running for an epic or roadmap; an exited session is still listed but does not count.
import type { SessionInfo } from '../../shared/ipc'

export function isLiveSession(session: SessionInfo): boolean {
  return session.state !== 'exited'
}

export function sessionsForEpic(sessions: readonly SessionInfo[], epicSlug: string): SessionInfo[] {
  return sessions.filter((session) => isLiveSession(session) && session.epicSlug === epicSlug)
}

/** Live sessions attached to one roadmap; these also count toward its epic through `epicSlug`. */
export function sessionsForRoadmap(sessions: readonly SessionInfo[], epicSlug: string, slug: string): SessionInfo[] {
  const ref = `${epicSlug}/${slug}`
  return sessions.filter((session) => isLiveSession(session) && session.attachment?.type === 'roadmap' && session.attachment.ref === ref)
}

export function runningCountForEpic(sessions: readonly SessionInfo[], epicSlug: string): number {
  return sessionsForEpic(sessions, epicSlug).length
}

/** Built once per session list, so sorting does not filter the sessions again for every epic. */
export function runningCountByEpic(sessions: readonly SessionInfo[]): Map<string, number> {
  const counts = new Map<string, number>()
  for (const session of sessions) {
    if (!isLiveSession(session) || !session.epicSlug) continue
    counts.set(session.epicSlug, (counts.get(session.epicSlug) ?? 0) + 1)
  }
  return counts
}
