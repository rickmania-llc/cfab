// What a bot works on, as something that has a page.

import type { EntityRef } from '../entity'
import type { BotLink } from '../ipc'

/** The page of the work; null for work of another store, which this app cannot show. */
export function entityOfLink(link: BotLink | undefined): EntityRef | null {
  if (!link?.here) return null
  const { kind, epic, feature, roadmap, project, runId } = link
  if (kind === 'run' && runId) return { entityType: 'run', ref: { run: runId } }
  if (kind === 'project' && project) return { entityType: 'project', ref: { project } }
  if (!epic) return null
  if (kind === 'feature' && feature) return { entityType: 'feature', ref: { epic, feature } }
  if (kind === 'roadmap' && roadmap) return { entityType: 'roadmap', ref: { epic, roadmap } }
  return kind === 'epic' ? { entityType: 'epic', ref: { epic } } : null
}
