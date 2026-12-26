// A run's recorded entry, kept current from the run's own topic and, once known, its feature's topic.
import type { RunRecord } from '../../shared/types/planning'
import { useTopic } from '../hooks/useTopic'
import { useFactoryQuery, type FactoryQueryResult } from './useFactory'

// Kept outside the ['factory','runs'] prefix, which the navigator's topic invalidates on every run write.
export function useRunRecord(runId: string, options?: { enabled?: boolean }): FactoryQueryResult<RunRecord | null> {
  const enabled = Boolean(runId) && (options?.enabled ?? true)
  const queryKey = ['run-record', runId]
  const result = useFactoryQuery(queryKey, () => window.cfab.store.getRunRecord(runId), { enabled })
  useTopic(`factory/runs/${runId}/*`, { enabled, holdAfterTerminal: true, queryKeys: [queryKey] })
  const record = result.data
  useTopic(record ? `planning/${record.epic}/features/${record.feature}/*` : '', {
    enabled: enabled && Boolean(record),
    queryKeys: [queryKey]
  })
  return result
}
