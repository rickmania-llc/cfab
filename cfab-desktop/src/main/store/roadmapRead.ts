// Maps a roadmap read's CLI result to the state every roadmap surface renders from.

import type { DataResult } from '../cli/envelope'
import type { RoadmapAvailableKind, RoadmapRead } from '../../shared/types/roadmap'
import { asRoadmapProblems } from '../../shared/roadmapShapes'

const AVAILABLE_KEYS: [string, RoadmapAvailableKind][] = [
  ['available_roadmaps', 'roadmaps'],
  ['available_epics', 'epics'],
  ['available_features', 'features']
]

function stringList(value: unknown[]): string[] {
  return value.filter((entry): entry is string => typeof entry === 'string')
}

/** Never throws: every outcome of a roadmap read becomes one `RoadmapRead` state. */
export function toRoadmapRead<T>(result: DataResult<unknown>, narrow: (data: unknown) => T | null): RoadmapRead<T> {
  if (result.ok) {
    const data = narrow(result.data)
    if (data !== null) return { state: 'ok', data }
    return { state: 'error', message: `cfab answered ${result.verb} in a shape this desktop does not know` }
  }
  const details = result.details ?? {}
  const message = result.message ?? `cfab ${result.verb} failed`
  switch (result.code) {
    case 'UNKNOWN_VERB':
    case 'USAGE_ERROR':
      return { state: 'unavailable' }
    case 'VALIDATION_ERROR': {
      for (const [key, kind] of AVAILABLE_KEYS) {
        const list = details[key]
        if (Array.isArray(list)) return { state: 'not_found', available: stringList(list), availableKind: kind }
      }
      if (details.reason === 'bad_name') return { state: 'not_found', available: [], availableKind: null }
      return { state: 'error', message }
    }
    case 'INTEGRITY_ERROR': {
      const problems = asRoadmapProblems(details.problems)
      if (problems.length > 0) return { state: 'invalid', problems }
      const reason = typeof details.reason === 'string' ? details.reason : 'invalid'
      return { state: 'invalid', problems: [{ path: '', reason, message }] }
    }
    default:
      return { state: 'error', message }
  }
}
