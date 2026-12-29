// The work that a bot can be put on by hand, and the change itself.

import type { BotLink, SessionInfo, WorkRef } from '../ipc'
import type { FeatureSummary } from '../types/planning'

export interface WorkChoice {
  /** Null for no work. */
  work: WorkRef | null
  title: string
  epicTitle: string | null
}

export interface WorkSources {
  epics: readonly { slug: string; name: string; features: readonly Pick<FeatureSummary, 'slug' | 'name' | 'status' | 'type' | 'plan_progress'>[] }[]
  roadmaps: readonly { epic: string; slug: string; name: string }[]
  projects: readonly { id: string; name: string }[]
}

export const NO_WORK: WorkChoice = { work: null, title: 'No work', epicTitle: null }

export function workChoices({ epics, roadmaps, projects }: WorkSources): WorkChoice[] {
  return [
    ...epics.flatMap(({ slug, name, features }): WorkChoice[] => [
      { work: { kind: 'epic', epic: slug }, title: name, epicTitle: null },
      ...features.map((feature): WorkChoice => ({ work: { kind: 'feature', epic: slug, feature: feature.slug }, title: feature.name, epicTitle: name })),
      ...roadmaps.filter(({ epic }) => epic === slug)
        .map((roadmap): WorkChoice => ({ work: { kind: 'roadmap', epic: slug, roadmap: roadmap.slug }, title: roadmap.name, epicTitle: name }))
    ]),
    ...projects.map(({ id, name }): WorkChoice => ({ work: { kind: 'project', project: id }, title: name, epicTitle: null }))
  ]
}

export function keyOfWork(work: WorkRef | null): string {
  return work ? Object.values(work).join('/') : ''
}

/** The words of the search are plain text and may stand anywhere in the title, the epic or the slugs. */
export function searchWork(choices: readonly WorkChoice[], query: string): WorkChoice[] {
  const wanted = query.trim().toLowerCase()
  if (!wanted) return [...choices]
  const slugOf = (work: WorkRef | null): string => (work ? keyOfWork(work).split('/').at(-1) ?? '' : '')
  return choices.filter(({ work, title, epicTitle }) => `${epicTitle ? `${epicTitle} / ` : ''}${title}\n${slugOf(work)}`.toLowerCase().includes(wanted))
}

/** Whether a bot is on this work already. A run is work on its feature. */
export function isOnWork(link: BotLink | undefined, work: WorkRef | null): boolean {
  if (!work || !link) return !work && !link
  if (!link.here) return false
  if (work.kind === 'project') return link.kind === 'project' && link.project === work.project
  if (link.epic !== work.epic) return false
  if (work.kind === 'feature') return link.feature === work.feature
  return link.kind === work.kind && (work.kind === 'epic' || link.roadmap === work.roadmap)
}

/** Puts a bot on other work; null, or why it was not done. The work it has already is no change, or it would lose its run. */
export async function changeWork(relink: (id: string, work: WorkRef | null) => Promise<string | null>, bot: Pick<SessionInfo, 'id' | 'link'>, work: WorkRef | null): Promise<string | null> {
  if (isOnWork(bot.link, work)) return null
  return relink(bot.id, work).catch((error: unknown) => (error instanceof Error ? error.message : String(error)))
}
