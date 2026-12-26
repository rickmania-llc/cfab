// attachmentToEntityRef (RD d9-terminal-dock R5) -- maps D:6's
// `SessionInfo.attachment` (`{type, ref}`, a compact slug-path shape) onto
// D:8's `EntityRef` discriminated union, so `TerminalStatusRow`'s EntityChip
// can consume it. Resolves the pre-flight "SessionInfo.attachment vs. D:8
// EntityRef shape agreement" item (RD Notes / R5 Notes / Resolved & Carried
// Decisions §6): verified against the executed D:6/D:8 scaffolds that
// `SessionAttachment` is neither an already-resolved `EntityRef` NOR a raw
// cfab-dir-relative store path (`resolveEntityRef`'s own input shape) --
// it's a third, more compact `{type, ref: 'epicSlug/childSlug'}` form, so
// this feature owns a small dedicated mapper rather than reusing
// `resolveEntityRef` (which would require reconstructing a full store path
// first, information this shape doesn't carry: which document filename,
// `.md` vs `.json`, etc.).
//
// Returns `null` for anything unrecognized/malformed -- an unresolvable
// attachment must degrade to cwd + uptime only, never a broken chip (R5
// acceptance).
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
