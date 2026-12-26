// The Code section's tab identities in one place, so every opener (navigator, Branches tab, diff tabs) reuses an
// already-open tab instead of adding a twin.
import type { OpenDocumentOptions } from '../workbench/centerDocument'
import type { CodeViewerPanelParams } from './CodeViewer'
import type { DiffViewerPanelParams } from './DiffViewer'
import type { GitFileDiffPanelParams } from './GitFileDiff'
import { baseName } from './sourcePath'

/** A commit id shortened, or a branch name as is. */
export function shortRef(ref: string): string {
  return /^[0-9a-f]{40,64}$/i.test(ref) ? ref.slice(0, 7) : ref
}

export function codeViewerDocument(
  root: string,
  relPath: string,
  options: { ref?: string; projectId?: string; base?: string } = {}
): OpenDocumentOptions<CodeViewerPanelParams> {
  const { ref, projectId, base } = options
  const params: CodeViewerPanelParams = { root, relPath, ...(projectId ? { projectId } : {}) }
  if (!ref) return { id: `code-viewer:${root}:${relPath}`, component: 'code-viewer', params, title: baseName(relPath) }
  return {
    id: `code-viewer:${root}:${relPath}@${ref}`,
    component: 'code-viewer',
    params: { ...params, ref, ...(base ? { base } : {}) },
    title: `${baseName(relPath)} (${shortRef(ref)})`
  }
}

export function gitFileDiffDocument(params: GitFileDiffPanelParams): OpenDocumentOptions<GitFileDiffPanelParams> {
  const { root, base, head, relPath } = params
  return {
    id: `git-file-diff:${root}:${base}...${head}:${relPath}`,
    component: 'git-file-diff',
    params,
    title: `${baseName(relPath)} (${shortRef(base)} ↔ ${shortRef(head)})`
  }
}

export function gitReviewDocument(root: string, projectId: string, base: string, head: string): OpenDocumentOptions<DiffViewerPanelParams> {
  return {
    id: `diff-viewer:git:${root}:${base}...${head}`,
    component: 'diff-viewer',
    params: { source: 'git', root, projectId, base, head },
    title: `Review ${shortRef(head)}`
  }
}
