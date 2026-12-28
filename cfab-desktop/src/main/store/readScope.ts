import { homedir } from 'node:os'
import { isAbsolute, join, normalize, sep } from 'node:path'
import type { Settings } from '@shared/ipc'

/** The CLI's derived search indexes, which the desktop never opens. */
const FORBIDDEN_BASENAMES = new Set(['knowledge.db', 'embeddings.npz'])

/**
 * Guards the renderer-facing `store.readArtifact` channel, which accepts any string: the path must be relative,
 * stay inside the store and not name a search index.
 */
export function isSafeRelativePath(relPath: string): boolean {
  if (!relPath || isAbsolute(relPath)) return false
  const normalized = normalize(relPath)
  if (normalized === '..' || normalized.startsWith(`..${sep}`)) return false
  const basename = normalized.split(sep).pop() ?? ''
  if (FORBIDDEN_BASENAMES.has(basename)) return false
  return true
}

export function hasCfabDirOverride(settings: Pick<Settings, 'cfabDirOverride'>): boolean {
  const override = settings.cfabDirOverride
  return typeof override === 'string' && override.trim().length > 0
}

/** The store a started session is told of: only another one than the usual has to be named. */
export function namedCfabDir(settings: Pick<Settings, 'cfabDirOverride'>): string | null {
  return hasCfabDirOverride(settings) ? (settings.cfabDirOverride as string) : null
}

/** The store root: the Settings override when one is set, else `~/.cfab`; never hard-code the default elsewhere. */
export function resolveCfabDir(settings: Pick<Settings, 'cfabDirOverride'>): string {
  return namedCfabDir(settings) ?? join(homedir(), '.cfab')
}
