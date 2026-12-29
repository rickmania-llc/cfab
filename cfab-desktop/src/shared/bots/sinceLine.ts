// What happened since the user last left Crew: a picture of then, compared with now.

import type { SessionInfo } from '../ipc'
import { isPaused, isTerminal } from '../runStatus'
import type { FactoryRunSummary } from '../types/factory'
import { asObject } from '../guards'

/** It is kept in a file, so it has only a time, IDs, names of verbs, slugs and statuses. */
export interface CrewPicture {
  at: string
  did: Record<string, string[]>
  runs: Record<string, string>
}

export type RunNow = Pick<FactoryRunSummary, 'run_id' | 'status' | 'testing_pause' | 'started_at' | 'completed_at' | 'epic_slug' | 'feature_slug'>
type BotNow = Pick<SessionInfo, 'id' | 'name' | 'link' | 'need' | 'since' | 'ended'>

const WRITTEN: Readonly<Record<string, string>> = {
  'create-feature': 'FRD', 'refine-frd': 'FRD', 'create-rd': 'RD', 'refine-rd': 'RD', 'create-plan': 'plan', 'refine-plan': 'plan'
}

const statusOf = (run: RunNow): string => (isPaused(run) ? 'paused' : run.status)
const slugOf = ({ link }: BotNow): string => link?.feature ?? link?.roadmap ?? link?.epic ?? link?.project ?? ''
const didOf = (bot: BotNow): string[] => (bot.link?.did ?? []).map((verb) => `${verb} ${slugOf(bot)}`.trim())

export function pictureOf(bots: readonly BotNow[], runs: readonly RunNow[], now: number): CrewPicture {
  return {
    at: new Date(now).toISOString(),
    did: Object.fromEntries(bots.map((bot) => [bot.id, didOf(bot)] as const).filter(([, did]) => did.length > 0)),
    runs: Object.fromEntries(runs.map((run) => [run.run_id, statusOf(run)]))
  }
}

/** Null for anything that is not a picture. */
export function pictureFrom(given: unknown): CrewPicture | null {
  const { at, did, runs } = asObject(given) ?? {}
  const [bots, states] = [asObject(did), asObject(runs)]
  if (typeof at !== 'string' || Number.isNaN(Date.parse(at)) || !bots || !states) return null
  const isText = (value: unknown): value is string => typeof value === 'string'
  return {
    at,
    did: Object.fromEntries(Object.entries(bots).map(([id, verbs]) => [id, Array.isArray(verbs) ? verbs.filter(isText) : []])),
    runs: Object.fromEntries(Object.entries(states).filter((entry): entry is [string, string] => isText(entry[1])))
  }
}

/** The runs that are in another state than in the picture. One from before it that it lacks came with another store. */
export function changedRuns({ at, runs: before }: CrewPicture, runs: readonly RunNow[]): RunNow[] {
  const since = (time: string | undefined): boolean => time !== undefined && Date.parse(time) >= Date.parse(at)
  return runs.filter((run) => (Object.hasOwn(before, run.run_id)
    ? before[run.run_id] !== statusOf(run)
    : since(isTerminal(run.status) ? run.completed_at : run.started_at)))
}

const SAID_OF_RUN: Readonly<Record<string, (name: string) => string>> = {
  failed: (name) => `the run of ${name} failed`,
  paused: (name) => `the run of ${name} was paused`,
  completed: (name) => `the run of ${name} finished`,
  completed_with_findings: (name) => `the run of ${name} finished`,
  running: (name) => `${name} went into the factory`
}

const THINGS_SAID = 3

/** One sentence without its full stop, or null when nothing is new. What needs the user is said first. */
export function sinceLine(picture: CrewPicture, bots: readonly BotNow[], runs: readonly RunNow[], nameOf: (run: RunNow) => string): string | null {
  const stopped = bots.filter(({ need, ended, since }) => need === 'stopped-unexpectedly' && (ended?.at ?? since) >= Date.parse(picture.at))
  const changed = changedRuns(picture, runs)
  const ofRuns = Object.entries(SAID_OF_RUN).map(([status, say]) => {
    const isNew = (run: RunNow): boolean => status !== 'running' || !Object.hasOwn(picture.runs, run.run_id) || picture.runs[run.run_id] === 'pending'
    return changed.filter((run) => statusOf(run) === status && isNew(run)).map((run) => say(nameOf(run)))
  })
  const written = bots.flatMap((bot) => {
    const before = Object.hasOwn(picture.did, bot.id) ? picture.did[bot.id] : []
    const verbs = (bot.link?.did ?? []).filter((verb, at) => Object.hasOwn(WRITTEN, verb) && !before.includes(didOf(bot)[at]))
    return verbs.map((verb) => `the ${WRITTEN[verb]} for ${bot.link?.title ?? slugOf(bot)} was written`)
  })
  const [failed, paused, finished, withFindings, began] = ofRuns
  const things = [...new Set([...stopped.map(({ name }) => `${name} stopped unexpectedly`), ...failed, ...paused, ...finished, ...withFindings, ...written, ...began])]
  if (things.length === 0) return null
  const said = things.slice(0, THINGS_SAID)
  const more = things.length - said.length
  if (more > 0) return `${said.join(', ')}, and ${more} more`
  return said.length === 1 ? said[0] : `${said.slice(0, -1).join(', ')}${said.length > 2 ? ',' : ''} and ${said.at(-1)}`
}
