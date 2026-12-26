// useSourceTree -- the FileTree's lazy, one-folder-at-a-time listing, since a source repo can be huge. Without a ref
// it lists the disk and re-lists on the shallow `source:{projectId}` watch; with a ref it lists that commit's tree
// through git and re-lists on the `git:{projectId}` watch, since a branch can move. Either signal is coarse, so a
// refresh re-lists every folder already loaded.
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTopic } from '../../hooks/useTopic'
import { registerQuery } from '../../hooks/queryRegistry'
import type { SourceEntry } from '../../../shared/types/code'

export interface SourceTreeState {
  /** `relPath -> entries` for every folder listed so far (the root is `''`). */
  nodes: ReadonlyMap<string, SourceEntry[]>
  /** `relPath`s currently in flight. */
  loadingPaths: ReadonlySet<string>
  /** Lists (or re-lists) one folder. */
  listDir: (relPath: string) => void
}

export function useSourceTree(root: string | undefined, projectId: string | undefined, ref?: string): SourceTreeState {
  const [nodes, setNodes] = useState<Map<string, SourceEntry[]>>(new Map())
  const [loadingPaths, setLoadingPaths] = useState<Set<string>>(new Set())
  const identity = root ? `${root}\0${ref ?? ''}` : ''
  const identityRef = useRef(identity)
  const nodesRef = useRef(nodes)
  // Latest-value refs, read only from callbacks.
  // eslint-disable-next-line react-hooks/refs
  identityRef.current = identity
  // eslint-disable-next-line react-hooks/refs
  nodesRef.current = nodes

  // A listing that lands after the root or ref changed belongs to the old tree and is dropped.
  const listDir = useCallback(
    (relPath: string) => {
      if (!root) return
      const requestedFor = identity
      const isCurrent = (): boolean => identityRef.current === requestedFor
      setLoadingPaths((prev) => new Set(prev).add(relPath))
      const listing = ref ? window.cfab.git.listTreeDir(root, ref, relPath) : window.cfab.source.listDir(root, relPath)
      listing
        .then((entries) => {
          if (!isCurrent()) return
          setNodes((prev) => {
            const next = new Map(prev)
            if (entries) next.set(relPath, entries)
            else next.delete(relPath)
            return next
          })
        })
        .catch(() => {
          if (!isCurrent()) return
          setNodes((prev) => {
            const next = new Map(prev)
            next.delete(relPath)
            return next
          })
        })
        .finally(() => {
          if (!isCurrent()) return
          setLoadingPaths((prev) => {
            const next = new Set(prev)
            next.delete(relPath)
            return next
          })
        })
    },
    [root, ref, identity]
  )

  // A new root or ref starts the tree over from its top level.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setNodes(new Map())
    setLoadingPaths(new Set())
    if (root) listDir('')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [identity])

  const refetchAll = useCallback(() => {
    if (!root) return
    const paths = new Set(nodesRef.current.keys())
    paths.add('')
    for (const relPath of paths) listDir(relPath)
  }, [root, listDir])

  useEffect(() => {
    if (!projectId || !root) return undefined
    return registerQuery(ref ? ['git', projectId, 'tree', root, ref] : ['source-tree', projectId], refetchAll)
  }, [projectId, root, ref, refetchAll])

  useTopic(projectId ? `${ref ? 'git' : 'source'}:${projectId}` : '', {
    enabled: Boolean(projectId && root),
    root
  })

  return { nodes, loadingPaths, listDir }
}
