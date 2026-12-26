import { homedir } from 'node:os'
import { isAbsolute, join, normalize, sep } from 'node:path'
import type { Settings } from '@shared/ipc'

/**
 * Basenames the reader must never open, even though they sit at the store
 * root (RD R2) -- these are CLI-internal derived indices (search/FTS/vector
 * is a CLI concern, locked D5); the reader owns no index logic.
 */
const FORBIDDEN_BASENAMES = new Set(['knowledge.db', 'embeddings.npz'])

/**
 * Whether a cfab-dir-relative path is safe for `readArtifact` to open:
 * not absolute, never traverses above the store root, and never one of the
 * CLI-internal derived-index files (RD R2 bounded read scope). This is the
 * one guard standing between the renderer-facing `store.readArtifact(path)`
 * channel (an arbitrary string over IPC) and the filesystem -- every
 * store-internal path the loaders/pathResolver construct is safe by
 * construction and never needs this check, but the generic primitive is
 * exposed directly to the renderer and must defend itself.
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

/** The store root: the Settings override when one is set, else `~/.cfab`; never hard-code the default elsewhere. */
export function resolveCfabDir(settings: Pick<Settings, 'cfabDirOverride'>): string {
  return hasCfabDirOverride(settings) ? (settings.cfabDirOverride as string) : join(homedir(), '.cfab')
}
