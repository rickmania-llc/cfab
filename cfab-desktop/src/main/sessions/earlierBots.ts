// The bots that were once on a piece of work and are not on it any more.

import type { EarlierEnd, WorkRef } from '../../shared/ipc'
import { lastDid } from '../../shared/bots/did'
import { asArray, asObject } from '../../shared/guards'
import { isSameStore } from './held/places'
import { textOf, timeOf, type SessionRecordFile } from './held/record'

type Link = Record<string, unknown>

/** An epic has everything in it, and a run of a feature is work on that feature. */
function isOn(link: Link, work: WorkRef, store: string): boolean {
  const there = textOf(link.store)
  if (there === null || !isSameStore(there, store)) return false
  if (work.kind === 'project') return link.project === work.project
  if (link.epic !== work.epic) return false
  if (work.kind === 'epic') return true
  return work.kind === 'feature' ? link.feature === work.feature : link.roadmap === work.roadmap
}

export interface EarlierPlace {
  id: string
  did: string
  at: number
  how: EarlierEnd
}

/** What *record* did on *work* and when it left it, or null for one that was never there or still is. */
export function earlierOn(record: SessionRecordFile, work: WorkRef, store: string): EarlierPlace | null {
  const now = record.link && isOn(record.link, work, store) ? record.link : null
  const before = asArray(record.earlier_links).map(asObject).filter((link): link is Link => link !== null && isOn(link, work, store))
  const { ended } = record
  if ((!now && before.length === 0) || (now && !ended)) return null
  const verbs = [...before, ...(now ? [now] : [])].flatMap((link) => asArray(link.did)).filter((verb): verb is string => typeof verb === 'string')
  const place = { id: record.id, did: lastDid(verbs) }
  if (ended) return { ...place, at: timeOf(ended.at), how: ended.how === 'unexpected' ? 'unexpected' : 'ended' }
  return { ...place, at: Math.max(...before.map((link) => timeOf(link.until))), how: 'moved' }
}

/** Only what names a work, whatever a window sends; null for what is none. */
export function cleanWork(given: unknown): WorkRef | null {
  const work = asObject(given)
  const [epic, feature, roadmap, project] = ['epic', 'feature', 'roadmap', 'project'].map((key) => textOf(work?.[key]))
  if (work?.kind === 'project') return project ? { kind: 'project', project } : null
  if (!epic) return null
  if (work?.kind === 'epic') return { kind: 'epic', epic }
  if (work?.kind === 'feature') return feature ? { kind: 'feature', epic, feature } : null
  return work?.kind === 'roadmap' && roadmap ? { kind: 'roadmap', epic, roadmap } : null
}
