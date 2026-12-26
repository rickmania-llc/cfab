// useCodeFile -- one source file's content for the code viewer. From disk it live-reloads on the file's own
// `file:{absolutePath}` topic; at a git ref it reads the blob and reloads on the `git:{projectId}` watch, since a
// branch can move. Both register a refetch, so the app-wide `store:reloaded` reset re-reads them too.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTopic } from '../../hooks/useTopic'
import { registerQuery } from '../../hooks/queryRegistry'
import type { QueryKey } from '../../../shared/topicBindings'
import { joinSourcePath } from '../sourcePath'

export interface CodeFileState {
  content: string | undefined
  exists: boolean
  isLoading: boolean
  /** Only set for a file read at a git ref. */
  binary?: boolean
  tooLarge?: boolean
  /** Increments on every re-read after the first, so opening a file is never mistaken for it changing. */
  reloadToken: number
}

const INITIAL_STATE: CodeFileState = { content: undefined, exists: false, isLoading: false, reloadToken: 0 }

interface FileRead {
  content: string
  exists: boolean
  binary?: boolean
  tooLarge?: boolean
}

export function useCodeFile(
  root: string | undefined,
  relPath: string | undefined,
  ref?: string,
  projectId?: string
): CodeFileState {
  const enabled = Boolean(root && relPath)
  const [state, setState] = useState<CodeFileState>(INITIAL_STATE)
  const hasLoadedRef = useRef(false)
  const identityKey = enabled ? `${root}\x00${relPath}\x00${ref ?? ''}` : ''

  const refetch = useCallback(() => {
    if (!root || !relPath) return
    const read: Promise<FileRead> = ref ? window.cfab.git.readBlob(root, ref, relPath) : window.cfab.source.readFile(root, relPath)
    read
      .then((result) => {
        setState((prev) => ({
          content: result.content,
          exists: result.exists,
          isLoading: false,
          binary: result.binary,
          tooLarge: result.tooLarge,
          reloadToken: hasLoadedRef.current ? prev.reloadToken + 1 : prev.reloadToken
        }))
        hasLoadedRef.current = true
      })
      .catch(() => setState((prev) => ({ ...prev, isLoading: false })))
    // `identityKey` stands for root, relPath and ref, which are read fresh through the closure.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [identityKey])

  // A new file identity resets the reload token and reads it afresh.
  useEffect(() => {
    hasLoadedRef.current = false
    if (!enabled) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setState(INITIAL_STATE)
      return
    }
    setState((prev) => ({ ...prev, isLoading: true, reloadToken: 0 }))
    refetch()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [identityKey, enabled])

  const queryKey: QueryKey | undefined =
    enabled && root && relPath ? (ref ? ['git', projectId ?? '', 'blob', root, ref, relPath] : ['source-file', root, relPath]) : undefined

  useEffect(() => {
    if (!queryKey) return undefined
    return registerQuery(queryKey, refetch)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [identityKey, enabled, refetch])

  const absolutePath = enabled && root && relPath ? joinSourcePath(root, relPath) : undefined
  const topic = ref ? (projectId ? `git:${projectId}` : '') : absolutePath ? `file:${absolutePath}` : ''
  useTopic(topic, {
    enabled: Boolean(topic),
    root,
    queryKeys: queryKey && !ref ? [queryKey] : undefined
  })

  return state
}
