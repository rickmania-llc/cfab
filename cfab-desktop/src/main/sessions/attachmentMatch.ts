// Session attachment rules, kept free of node-pty and Electron so plain Node can load them.

import type { BotLink, SessionAttachment, SessionInfo, WorkRef } from '../../shared/ipc'
import type { ActivityCorrelationInput, EntityRef } from '../../shared/types/topics'

/** The work of a session that the app holds, in the form a record has it. A link cannot name a quest. */
export function linkOfAttachment({ type, ref }: SessionAttachment, epicTitle: string | undefined): BotLink {
  const [first, second] = ref.split('/')
  if (type === 'project') return { kind: 'project', project: ref, title: null, epicTitle: null, here: true, inBranch: true }
  const link = { epic: first, title: null, epicTitle: epicTitle ?? first, here: true, inBranch: true }
  return type === 'feature' || type === 'roadmap' ? { ...link, kind: type, [type]: second } : { ...link, kind: 'epic' }
}

/** The epic a session belongs to, parsed from its attachment: the ref itself for an epic, its first segment for a child. */
export function deriveEpicSlug(attachment: SessionInfo['attachment']): string | null {
  if (!attachment) return null
  if (attachment.type === 'epic') return attachment.ref
  if (attachment.type === 'quest' || attachment.type === 'feature' || attachment.type === 'roadmap') {
    return attachment.ref.split('/')[0] ?? null
  }
  return null
}

/** Whether a watcher entity is the one a session is attached to: the same kind and the same `{parents}/{id}` path. */
export function matchesAttachment(attachment: SessionInfo['attachment'], entityRef: EntityRef | undefined): boolean {
  if (!attachment || !entityRef) return false
  if (entityRef.kind !== attachment.type) return false
  return entityRefPath(entityRef) === attachment.ref
}

/** A watcher event names an entity, not a file, so the line is no finer than that. */
export function describeCorrelation(input: ActivityCorrelationInput): string {
  const ref = input.entityRef
  if (!ref) return 'activity detected'
  switch (ref.kind) {
    case 'feature':
      return `writing in feature ${ref.id}`
    case 'quest':
      return `writing in quest ${ref.id}`
    case 'epic':
      return `updating epic ${ref.id}`
    default:
      return `activity in ${ref.id}`
  }
}

export function entityRefPath(ref: EntityRef): string {
  return ref.parents && ref.parents.length > 0 ? `${ref.parents.join('/')}/${ref.id}` : ref.id
}

/** The other way round: what the app writes down when a session of its own is put on a work. */
export function attachmentOfWork(work: WorkRef): SessionAttachment {
  if (work.kind === 'project') return { type: 'project', ref: work.project }
  if (work.kind === 'epic') return { type: 'epic', ref: work.epic }
  return { type: work.kind, ref: `${work.epic}/${work.kind === 'feature' ? work.feature : work.roadmap}` }
}
