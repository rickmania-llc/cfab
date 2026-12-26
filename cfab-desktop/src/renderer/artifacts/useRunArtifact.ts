// Reads one run artifact and keeps it current: run-dir files refresh from the run's topic, mirror files from the feature's.
import type { ReadArtifactResult } from '../../shared/ipc'
import { artifactStorePath, type RunArtifactScope } from '../../shared/runArtifacts'
import type { QueryKey } from '../../shared/topicBindings'
import { useTopic } from '../hooks/useTopic'
import { useFactoryQuery, type FactoryQueryResult } from '../factory/useFactory'

// Kept outside the ['factory','runs'] prefix: the navigator's topic invalidates that whole prefix on any run's write.
export function runArtifactQueryKey(runId: string, name: string, scope: RunArtifactScope): QueryKey {
  return scope.kind === 'run' ? ['factory', 'artifact', runId, name] : ['report', scope.epic, scope.feature, runId, name]
}

export function useRunArtifact(
  runId: string,
  name: string,
  scope: RunArtifactScope,
  options?: { enabled?: boolean }
): FactoryQueryResult<ReadArtifactResult> {
  const enabled = Boolean(runId && name) && (options?.enabled ?? true)
  const path = artifactStorePath(scope, runId, name)
  const queryKey = runArtifactQueryKey(runId, name, scope)
  const result = useFactoryQuery(queryKey, () => window.cfab.store.readArtifact(path), { enabled })
  useTopic(`factory/runs/${runId}/*`, {
    enabled: enabled && scope.kind === 'run',
    holdAfterTerminal: true,
    queryKeys: [queryKey]
  })
  useTopic(scope.kind === 'mirror' ? `planning/${scope.epic}/features/${scope.feature}/*` : '', {
    enabled: enabled && scope.kind === 'mirror'
  })
  return result
}
