import type { SpawnResult } from './spawn'
import { asObject, asString } from '../../shared/guards'

/** `how` is `ended`, `forced` or `failed`, the last with a reason. */
export interface SessionEndAnswer {
  id: string
  how: string
  reason: string | null
}

/** What `cfab sessions end --json` says of each session, whether or not all of them ended; null without an answer. */
export function sessionEndAnswers({ stdout }: Pick<SpawnResult, 'stdout'>): SessionEndAnswer[] | null {
  let answer: Record<string, unknown> | null
  try {
    answer = asObject(JSON.parse(stdout))
  } catch {
    return null
  }
  const told = asObject(answer?.post_cascade) ?? asObject(asObject(answer?.error)?.details)
  if (!Array.isArray(told?.sessions)) return null
  return told.sessions.flatMap((each) => {
    const session = asObject(each)
    const id = asString(session?.id)
    return session && id ? [{ id, how: asString(session.how) ?? 'failed', reason: asString(session.reason) }] : []
  })
}
