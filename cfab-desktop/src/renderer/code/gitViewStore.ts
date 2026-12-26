// The Code section's selection and git view mode. A store rather than navigator state because the navigator
// unmounts on every section switch, and the Branches tab and code viewers need to agree with it.
import { create } from 'zustand'
import type { ProjectPathResolution } from '../../shared/types/knowledge'

export type GitViewMode =
  | { kind: 'worktree' }
  | { kind: 'browse'; ref: string }
  | { kind: 'compare'; base: string; head: string }

const WORKTREE: GitViewMode = { kind: 'worktree' }

interface GitViewState {
  projectId: string | undefined
  resolution: ProjectPathResolution | null
  isResolving: boolean
  mode: GitViewMode
  changedOnly: boolean
  /** A path the tree should expand to, select and scroll into view; the nonce makes a repeat request fire again. */
  revealRequest: { relPath: string; nonce: number } | null
  selectProject: (projectId: string | undefined) => void
  /** Shows `projectId` in `mode`; a compare starts narrowed to its changed files. */
  openGitView: (projectId: string, mode: GitViewMode) => void
  setMode: (mode: GitViewMode) => void
  setChangedOnly: (changedOnly: boolean) => void
  requestReveal: (relPath: string) => void
}

let resolveToken = 0

export const useGitViewStore = create<GitViewState>((set, get) => ({
  projectId: undefined,
  resolution: null,
  isResolving: false,
  mode: WORKTREE,
  changedOnly: false,
  revealRequest: null,

  // Re-selecting a project, even the current one, re-resolves its root rather than trusting a cached path.
  selectProject: (projectId) => {
    resolveToken += 1
    const token = resolveToken
    set({ projectId, resolution: null, isResolving: Boolean(projectId), mode: WORKTREE, changedOnly: false, revealRequest: null })
    if (!projectId) return
    window.cfab.store
      .resolveSourceRoot(projectId)
      .catch((): ProjectPathResolution => ({ project_id: projectId, path: null, branch: '', exists: false }))
      .then((resolution) => {
        if (token === resolveToken) set({ resolution, isResolving: false })
      })
  },

  openGitView: (projectId, mode) => {
    if (get().projectId !== projectId) get().selectProject(projectId)
    set({ mode, changedOnly: mode.kind === 'compare' })
  },

  setMode: (mode) => set({ mode, changedOnly: mode.kind === 'compare' ? get().changedOnly : false }),
  setChangedOnly: (changedOnly) => set({ changedOnly }),
  requestReveal: (relPath) => set({ revealRequest: { relPath, nonce: (get().revealRequest?.nonce ?? 0) + 1 } })
}))
