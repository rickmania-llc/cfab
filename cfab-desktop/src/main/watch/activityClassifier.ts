import type { ActivityCorrelationInput, ActivityEntry, EntityRef, TopicEvent } from '../../shared/types/topics'

/**
 * One change is one entry. A broader topic has its own beside the narrower ones only when it is about an entity: what
 * else changes at the root is an index, which follows the change below it.
 */
export function ownActivityEntry(event: TopicEvent, own: { count: number; entityRef?: EntityRef }, timestamp?: number): ActivityEntry | null {
  if (own.count === event.count) return toActivityEntry(event, timestamp)
  return own.count > 0 && own.entityRef ? toActivityEntry({ ...event, ...own }, timestamp) : null
}

export function toActivityEntry(event: TopicEvent, timestamp: number = Date.now()): ActivityEntry {
  return {
    topic: event.topic,
    entityRef: event.entityRef,
    classification: classify(event),
    count: event.count,
    timestamp
  }
}

export function toCorrelationInput(event: TopicEvent, timestamp: number = Date.now()): ActivityCorrelationInput {
  return { topic: event.topic, entityRef: event.entityRef, timestamp }
}

/** A coalesced event carries no file content, so the line says what changed, not what it now says. */
function classify(event: TopicEvent): string {
  const suffix = event.count > 1 ? ` (${event.count} changes)` : ''
  const description = event.entityRef ? describeEntity(event.entityRef) : describeTopicRoot(event.topic)
  return `${description}${suffix}`
}

function describeEntity(ref: EntityRef): string {
  switch (ref.kind) {
    case 'project':
      return `knowledge: ${ref.id} updated`
    case 'integration':
      return `integration ${ref.id} updated`
    case 'epic':
      return `epic ${ref.id} updated`
    case 'quest':
      return `quest ${formatWithParents(ref)} updated`
    case 'feature':
      return `feature ${formatWithParents(ref)} updated`
    case 'roadmap':
      return `roadmap ${formatWithParents(ref)} updated`
    case 'run':
      return `run ${ref.id} updated`
    case 'backlog':
      return `backlog of ${ref.id} changed`
    case 'source-root':
      return `source root ${ref.id} changed`
    default:
      return `${ref.kind} ${ref.id} updated`
  }
}

function formatWithParents(ref: EntityRef): string {
  return ref.parents && ref.parents.length > 0 ? `${ref.parents.join('/')}/${ref.id}` : ref.id
}

function describeTopicRoot(topic: string): string {
  if (topic === 'knowledge/*') return 'knowledge base updated'
  if (topic === 'planning/*') return 'planning updated'
  if (topic === 'factory/runs/*') return 'factory runs updated'
  if (topic === 'backlogs/*') return 'backlogs changed'
  if (topic === 'branch') return 'branch switched'
  return `${topic} updated`
}
