// useDiffArtifact -- reads a factory DIFF.md and parses it into per-file hunks in the renderer.
import { useCallback, useEffect, useState } from 'react'
import { registerQuery } from '../../hooks/queryRegistry'
import { parseDiffArtifact, type DiffPatch } from '../patch'

export interface DiffArtifactState {
  patch: DiffPatch | undefined
  isLoading: boolean
  error: Error | null
}

function toError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err))
}

const MISSING: DiffPatch = { run: '', range: '', files: [], degraded: true }

export function useDiffArtifact(diffArtifactPath: string | undefined): DiffArtifactState {
  const [state, setState] = useState<DiffArtifactState>({ patch: undefined, isLoading: Boolean(diffArtifactPath), error: null })

  const refetch = useCallback(() => {
    if (!diffArtifactPath) return
    setState((prev) => ({ ...prev, isLoading: true }))
    window.cfab.store
      .readArtifact(diffArtifactPath)
      .then((result) =>
        setState({ patch: result.exists ? parseDiffArtifact(result.content) : MISSING, isLoading: false, error: null })
      )
      .catch((err: unknown) => setState({ patch: undefined, isLoading: false, error: toError(err) }))
  }, [diffArtifactPath])

  // Re-reads when the panel's artifact identity changes.
  useEffect(() => {
    if (!diffArtifactPath) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setState({ patch: undefined, isLoading: false, error: null })
      return
    }
    refetch()
  }, [diffArtifactPath, refetch])

  useEffect(() => {
    if (!diffArtifactPath) return undefined
    return registerQuery(['diff-artifact', diffArtifactPath], refetch)
  }, [diffArtifactPath, refetch])

  return state
}
