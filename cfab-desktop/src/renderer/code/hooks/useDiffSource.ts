// Where the stacked diff review gets its patch: a factory run's DIFF.md, or a live `git diff` of a branch from its
// merge-base. A live review's "viewed" marks are keyed to the merge-base and branch tip, so new commits reset them.
import { useMemo } from 'react'
import { useTopic } from '../../hooks/useTopic'
import type { DiffViewerPanelParams } from '../DiffViewer'
import { shortRef } from '../codeDocuments'
import { parseUnifiedDiff, type DiffPatch } from '../patch'
import { baseName } from '../sourcePath'
import { useDiffArtifact } from './useDiffArtifact'
import { useGitQuery } from './useGit'

export interface DiffSource {
  patch: DiffPatch | undefined
  isLoading: boolean
  label: string
  runRef?: string
  range?: string
  /** The localStorage key "viewed" marks are kept under; absent until the source is known. */
  viewedKey?: string
  truncated?: boolean
  /** Why a live diff could not be read. */
  error?: string
}

export function isGitDiffParams(params: DiffViewerPanelParams): boolean {
  return params.source === 'git' && Boolean(params.root && params.projectId && params.base && params.head)
}

export function useDiffSource(params: DiffViewerPanelParams): DiffSource {
  const isGit = isGitDiffParams(params)
  const root = params.root ?? ''
  const projectId = params.projectId ?? ''
  const base = params.base ?? ''
  const head = params.head ?? ''
  const artifact = useDiffArtifact(isGit ? undefined : params.diffArtifactPath)
  useTopic(isGit ? `git:${projectId}` : '', { enabled: isGit, root })
  const live = useGitQuery(['git', projectId, 'patch', root, base, head], () => window.cfab.git.patch(root, base, head), isGit)

  const livePatch = useMemo((): DiffPatch | undefined => {
    if (!live.data) return undefined
    return { run: '', range: '', files: live.data.ok ? parseUnifiedDiff(live.data.text) : [], degraded: !live.data.ok }
  }, [live.data])

  if (isGit) {
    const data = live.data
    return {
      patch: livePatch,
      isLoading: !data,
      label: `${shortRef(base)} … ${shortRef(head)}`,
      range: data?.mergeBase ? `merge-base ${data.mergeBase.slice(0, 7)}` : undefined,
      viewedKey: data?.ok ? `git:${root}:${data.mergeBase ?? base}..${data.headOid ?? head}` : undefined,
      truncated: data?.truncated,
      error: data && !data.ok ? (data.error === 'unknown-ref' ? `${shortRef(base)} or ${shortRef(head)} no longer exists` : data.error) : undefined
    }
  }

  const path = params.diffArtifactPath
  return {
    patch: artifact.patch,
    isLoading: artifact.isLoading,
    label: path ? baseName(path.replace(/\\/g, '/')) : '',
    runRef: params.runRef ?? (artifact.patch?.run || undefined),
    range: artifact.patch?.range || undefined,
    viewedKey: path
  }
}
