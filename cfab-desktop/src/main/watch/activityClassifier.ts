// Enriches a classified+coalesced topic event into the two downstream
// consumer feed shapes (RD d4-watcher-topics R7): the `activity:entry`
// human-readable feed line D:14's activity panel consumes, and the
// SessionRegistry activity-correlation input D:6 consumes. This feature
// defines both shapes and drives the enrichment; D:14/D:6 own their own
// consumers (the panel/follow-mode/filtering, and session correlation/
// last-activity derivation, respectively) -- neither is built here. Pure --
// no fs/electron import.

import type { ActivityCorrelationInput, ActivityEntry, EntityRef, TopicEvent } from '../../shared/types/topics'

/** Builds the `activity:entry` shape D:14 consumes from a coalesced topic event. */
export function toActivityEntry(event: TopicEvent, timestamp: number = Date.now()): ActivityEntry {
  return {
    topic: event.topic,
    entityRef: event.entityRef,
    classification: classify(event),
    count: event.count,
    timestamp
  }
}

/** Builds the SessionRegistry correlation-input shape D:6 consumes from a coalesced topic event. */
export function toCorrelationInput(event: TopicEvent, timestamp: number = Date.now()): ActivityCorrelationInput {
  return { topic: event.topic, entityRef: event.entityRef, timestamp }
}

/**
 * A human-readable classification line for the fired topic + its resolved
 * entity (if any). Deliberately conservative about what it claims: a
 * coalesced `TopicEvent` never carries file *content* (a run's phase, a
 * quest's status, ...) -- only the topic, a count, and a coarse
 * `entityRef` -- so this describes *what changed*, not *what it now says*.
 * D:14 is free to enrich further (e.g. by reading the entity through
 * `store.*`) when it renders the feed; this is the baseline every entry
 * always has.
 */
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
  if (topic === 'branch') return 'branch switched'
  return `${topic} updated`
}
