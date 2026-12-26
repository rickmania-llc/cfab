// Session attachment rules, kept free of node-pty and Electron so plain Node can load them.

import type { SessionInfo } from '../../shared/ipc'
import type { EntityRef } from '../../shared/types/topics'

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

export function entityRefPath(ref: EntityRef): string {
  return ref.parents && ref.parents.length > 0 ? `${ref.parents.join('/')}/${ref.id}` : ref.id
}
