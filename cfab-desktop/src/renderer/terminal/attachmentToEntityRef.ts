// A session attachment is a compact `{type, ref: 'epic/child'}`, neither an EntityRef nor a store path. A malformed
// one gives null, so no chip is shown.
import type { EntityRef } from '../../shared/entity'
import type { SessionAttachment } from '../../shared/ipc'

export function attachmentToEntityRef(attachment: SessionAttachment | undefined): EntityRef | null {
  if (!attachment) return null

  switch (attachment.type) {
    case 'epic':
      return attachment.ref ? { entityType: 'epic', ref: { epic: attachment.ref } } : null
    case 'project':
      return attachment.ref ? { entityType: 'project', ref: { project: attachment.ref } } : null
    case 'feature': {
      const [epic, feature] = attachment.ref.split('/')
      return epic && feature ? { entityType: 'feature', ref: { epic, feature } } : null
    }
    case 'quest': {
      const [epic, quest] = attachment.ref.split('/')
      return epic && quest ? { entityType: 'quest', ref: { epic, quest } } : null
    }
    case 'roadmap': {
      const [epic, roadmap] = attachment.ref.split('/')
      return epic && roadmap ? { entityType: 'roadmap', ref: { epic, roadmap } } : null
    }
    default:
      return null
  }
}
