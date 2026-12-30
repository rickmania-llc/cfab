import { promises as fs } from 'node:fs'
import { join } from 'node:path'

/** Directory identity (`dev:ino`) of the store trees the main watcher holds, keyed by store-relative path. */
export type TreeIdentity = Record<string, string>

const TOP_LEVEL_TREES = ['planning', 'knowledge', 'factory', 'backlogs', 'knowledge/projects', 'planning/epics'] as const

/** True when any tree was replaced, appeared or disappeared since the previous snapshot. */
export function reopenNeeded(previous: TreeIdentity, current: TreeIdentity): boolean {
  const keys = new Set([...Object.keys(previous), ...Object.keys(current)])
  for (const key of keys) {
    if (previous[key] !== current[key]) return true
  }
  return false
}

async function identityOf(path: string): Promise<string | null> {
  try {
    const stats = await fs.stat(path, { bigint: true })
    return stats.isDirectory() ? `${stats.dev}:${stats.ino}` : null
  } catch {
    return null
  }
}

async function childDirectories(path: string): Promise<string[]> {
  try {
    const entries = await fs.readdir(path, { withFileTypes: true })
    return entries.filter((entry) => entry.isDirectory()).map((entry) => entry.name)
  } catch {
    return []
  }
}

/** Snapshots the top-level trees and the directory of every project, epic and backlog. */
export async function snapshotTreeIdentity(cfabDir: string): Promise<TreeIdentity> {
  const snapshot: TreeIdentity = {}
  const record = async (rel: string): Promise<void> => {
    const identity = await identityOf(join(cfabDir, rel))
    if (identity !== null) snapshot[rel] = identity
  }
  await Promise.all(TOP_LEVEL_TREES.map(record))
  const projectIds = await childDirectories(join(cfabDir, 'knowledge', 'projects'))
  const epicSlugs = await childDirectories(join(cfabDir, 'planning', 'epics'))
  const backlogs = await childDirectories(join(cfabDir, 'backlogs'))
  await Promise.all([
    ...backlogs.map((id) => record(`backlogs/${id}`)),
    ...projectIds.map((id) => record(`knowledge/projects/${id}`)),
    ...epicSlugs.map((slug) => record(`planning/epics/${slug}`))
  ])
  return snapshot
}
