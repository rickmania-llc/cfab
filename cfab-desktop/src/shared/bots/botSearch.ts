// Finds bots by what a user would call them.

import type { SessionInfo } from '../ipc'

type Searched = Pick<SessionInfo, 'name' | 'job' | 'link' | 'cwd'>

function fieldsOf({ name, job, link, cwd }: Searched): (string | null | undefined)[] {
  return [name, job, link?.title, link?.epicTitle, link?.epic, link?.feature, link?.roadmap, link?.project, cwd]
}

export function searchBots<Session extends Searched>(sessions: readonly Session[], query: string): readonly Session[] {
  const wanted = query.trim().toLowerCase()
  if (!wanted) return sessions
  return sessions.filter((session) => fieldsOf(session).some((field) => field?.toLowerCase().includes(wanted)))
}
