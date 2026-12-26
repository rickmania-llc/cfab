// The allowlist of project source roots a renderer may name: the CLI-resolved project roots, never the cfab
// store. Shared by the source watchers and the git service, so a renderer-supplied root is judged the same way
// everywhere.
import { stat } from 'node:fs/promises'
import { isAbsolute, relative } from 'node:path'

/** Long enough that rapid navigator opens don't re-shell `cfab`, short enough that a newly indexed project works without a restart. */
const PROJECT_ROOTS_CACHE_TTL_MS = 30_000

/** Whether `child` is `parent` itself or nested inside it -- computed via `path.relative` so it holds across platforms/separators. */
export function isPathWithin(parent: string, child: string): boolean {
  const rel = relative(parent, child)
  return rel === '' || (!rel.startsWith('..') && !isAbsolute(rel))
}

// Keeps the last-known-good list when the CLI fails, so a transient error never widens or empties the allowlist.
export class ProjectRootCache {
  private readonly getProjectRoots: () => Promise<string[]>
  private cached: string[] = []
  private cachedAt = 0

  constructor(getProjectRoots: () => Promise<string[]>) {
    this.getProjectRoots = getProjectRoots
  }

  async isWithinAllowedRoot(candidate: string): Promise<boolean> {
    const roots = await this.roots()
    return roots.some((root) => isPathWithin(root, candidate))
  }

  private async roots(): Promise<string[]> {
    if (Date.now() - this.cachedAt < PROJECT_ROOTS_CACHE_TTL_MS) return this.cached
    try {
      this.cached = await this.getProjectRoots()
      this.cachedAt = Date.now()
    } catch {
      // Keep the last-known-good list.
    }
    return this.cached
  }
}

export interface ProjectRootGuardDeps {
  getCfabDir: () => Promise<string>
  projectRoots: ProjectRootCache
}

// An existing directory inside a CLI-resolved project root that neither is nor overlaps the cfab store.
export async function isAllowedProjectRoot(root: string, deps: ProjectRootGuardDeps): Promise<boolean> {
  if (!root || typeof root !== 'string' || !isAbsolute(root)) return false
  const cfabDir = await deps.getCfabDir()
  if (isPathWithin(cfabDir, root) || isPathWithin(root, cfabDir)) return false
  if (!(await deps.projectRoots.isWithinAllowedRoot(root))) return false
  try {
    return (await stat(root)).isDirectory()
  } catch {
    return false
  }
}
