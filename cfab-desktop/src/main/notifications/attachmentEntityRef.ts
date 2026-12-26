// Kept free of Electron so plain Node can load it.

import type { SessionAttachment } from '../../shared/ipc'
import type { EntityRef } from '../../shared/entity'

/** The bell's chip target for a session attachment; a roadmap is checked before the feature fall-through. */
export function attachmentToEntityRef(attachment?: SessionAttachment): EntityRef | undefined {
  if (!attachment) return undefined
  if (attachment.type === 'epic') return { entityType: 'epic', ref: { epic: attachment.ref } }
  if (attachment.type === 'project') return { entityType: 'project', ref: { project: attachment.ref } }
  const [epic, child] = attachment.ref.split('/')
  if (!epic || !child) return undefined
  if (attachment.type === 'roadmap') return { entityType: 'roadmap', ref: { epic, roadmap: child } }
  return attachment.type === 'quest'
    ? { entityType: 'quest', ref: { epic, quest: child } }
    : { entityType: 'feature', ref: { epic, feature: child } }
}
