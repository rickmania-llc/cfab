// Groupings of the shared `list roadmaps` answer for the board badge, the epic strip and the navigator.
// An invalid entry has no status, so it counts as active: hiding a roadmap the user cannot read is worse.

import type { RoadmapListEntry, RoadmapSummary } from '../types/roadmap'

export interface EpicRoadmapSummary {
  active: number
  openAsks: number
  invalid: boolean
  singleSlug: string | null
}

function isArchived(entry: RoadmapListEntry): entry is RoadmapSummary {
  return entry.valid && entry.status === 'archived'
}

/** Per epic with an active or invalid roadmap: the badge's counts, and the one slug to open when there is one. */
export function summarizeRoadmapsByEpic(entries: readonly RoadmapListEntry[]): Map<string, EpicRoadmapSummary> {
  const map = new Map<string, EpicRoadmapSummary & { slugs: string[] }>()
  for (const entry of entries) {
    if (entry.valid && entry.status === 'archived') continue
    const summary = map.get(entry.epic) ?? { active: 0, openAsks: 0, invalid: false, singleSlug: null, slugs: [] }
    summary.active += 1
    summary.slugs.push(entry.slug)
    if (entry.valid) summary.openAsks += entry.counts.open_asks
    else summary.invalid = true
    map.set(entry.epic, summary)
  }
  return new Map([...map].map(([epic, { slugs, ...summary }]) => [epic, { ...summary, singleSlug: summary.active === 1 ? slugs[0] : null }]))
}

function activityTime(entry: RoadmapSummary): number {
  const ms = entry.last_activity_at ? Date.parse(entry.last_activity_at) : Number.NaN
  return Number.isNaN(ms) ? Number.NEGATIVE_INFINITY : ms
}

/** One epic's strip: valid active roadmaps newest activity first, then invalid ones by slug; archived ones apart. */
export function stripEntries(entries: readonly RoadmapListEntry[], epic: string): { cards: RoadmapListEntry[]; archived: RoadmapSummary[] } {
  const own = entries.filter((entry) => entry.epic === epic)
  const active = own.filter((entry): entry is RoadmapSummary => entry.valid && entry.status !== 'archived')
  const invalid = own.filter((entry) => !entry.valid)
  active.sort((a, b) => activityTime(b) - activityTime(a) || a.slug.localeCompare(b.slug))
  invalid.sort((a, b) => a.slug.localeCompare(b.slug))
  return { cards: [...active, ...invalid], archived: own.filter(isArchived) }
}

/** The delete-epic dialogs' extra sentence, since deleting an epic deletes its roadmaps without refusing. */
export function roadmapDeleteNote(count: number): string {
  if (count <= 0) return ''
  return count === 1 ? 'Its 1 roadmap is deleted with it.' : `Its ${count} roadmaps are deleted with it.`
}

/** Every entry, archived and invalid included, grouped by epic in slug order: the navigator's rows. */
export function roadmapsByEpic(entries: readonly RoadmapListEntry[]): Map<string, RoadmapListEntry[]> {
  const map = new Map<string, RoadmapListEntry[]>()
  for (const entry of entries) map.set(entry.epic, [...(map.get(entry.epic) ?? []), entry])
  for (const list of map.values()) list.sort((a, b) => a.slug.localeCompare(b.slug))
  return map
}
