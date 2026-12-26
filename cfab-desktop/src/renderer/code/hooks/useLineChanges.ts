// Which lines of an open file differ, for the editor's change markers: the working copy against HEAD, or a file at a
// ref against where it forked from `base` (HEAD when omitted). A working copy refreshes on its own file topic as well
// as the project's git watch, so an edit and a commit both redraw the markers.
import { useEffect } from 'react'
import { registerQuery } from '../../hooks/queryRegistry'
import type { GitLineChangeResult } from '../../../shared/types/git'
import { useGitQuery } from './useGit'

export function useLineChanges(
  root: string | undefined,
  relPath: string | undefined,
  options: { ref?: string; base?: string; projectId?: string; enabled: boolean }
): GitLineChangeResult | undefined {
  const { ref, base, projectId, enabled } = options
  const active = Boolean(enabled && root && relPath)
  const target = ref ? (base ? { ref, base } : { ref }) : undefined
  const query = useGitQuery(
    ['git', projectId ?? '', 'lines', root ?? '', relPath ?? '', ref ?? '', base ?? ''],
    () => window.cfab.git.lineChanges(root ?? '', relPath ?? '', target),
    active
  )
  const { refetch } = query

  useEffect(() => {
    if (!active || ref || !root || !relPath) return undefined
    return registerQuery(['source-file', root, relPath, 'lines'], refetch)
  }, [active, ref, root, relPath, refetch])

  return query.data
}
