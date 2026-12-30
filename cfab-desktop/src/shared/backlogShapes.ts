// The answers of `cfab backlog` that the app reads. Keys it does not know are left out; one that is missing makes the
// whole answer invalid, because a number that is not there must never be shown as zero.

type Take<T> = (value: unknown) => T
type Taken<T> = T extends Take<infer Value> ? Value : never
type Shape = Record<string, Take<unknown>>
type Shaped<S extends Shape> = { [Key in keyof S]: Taken<S[Key]> }

class Unfit extends Error {}

const text: Take<string> = (value) => {
  if (typeof value !== 'string') throw new Unfit()
  return value
}
const count: Take<number> = (value) => {
  if (typeof value !== 'number' || !Number.isInteger(value)) throw new Unfit()
  return value
}
const flag: Take<boolean> = (value) => {
  if (typeof value !== 'boolean') throw new Unfit()
  return value
}
const orNull = <T>(take: Take<T>): Take<T | null> => (value) => (value === null ? null : take(value))
const listOf = <T>(take: Take<T>): Take<T[]> => (value) => {
  if (!Array.isArray(value)) throw new Unfit()
  return value.map(take)
}
const orElse = <T>(take: Take<T>, missing: T): Take<T> => (value) => (value === undefined ? missing : take(value))
const either = <A, B>(first: Take<A>, second: Take<B>): Take<A | B> => (value) => {
  try {
    return first(value)
  } catch {
    return second(value)
  }
}
const shape = <S extends Shape>(keys: S): Take<Shaped<S>> => (value) => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new Unfit()
  const given = value as Record<string, unknown>
  return Object.fromEntries(Object.entries(keys).map(([key, take]) => [key, take(given[key])])) as Shaped<S>
}

const firstOf = <T>([first]: T[]): T => {
  if (first === undefined) throw new Unfit()
  return first
}

const optionalText = orElse(orNull(text), null)
const optionalCount = orElse(orNull(count), null)

const placeShape = shape({ path: orNull(text), line: orNull(count), symbol: optionalText, commit: optionalText })
const evidence = orElse(listOf(shape({ ref: optionalText, note: optionalText })), [])
const checkShape = shape({ result: text, commit: optionalText, at: optionalText, by: optionalText, note: optionalText, fixed_in: optionalText, evidence })
const featureShape = shape({ epic: text, feature: text })

// One that cannot be read has no kind.
const waitingShape = shape({ id: text, kind: orNull(text), sender: orNull(text), state: text, read_by: listOf(text) })
const goodCounts = shape({
  project_id: text, open: count, planned: count, fixed: count, dismissed: count, all: count,
  open_by_impact: shape({ critical: count, high: count, medium: count, low: count }),
  maybe_pairs: count, proposals: listOf(waitingShape)
})
const brokenCounts = shape({ project_id: text, problem: text })

const rowShape = shape({
  item: text, project_id: text, number: count, type: text, type_sure: flag, impact: text, title: text, state: text,
  description: orElse(text, ''), senders: orElse(listOf(text), []), place: orNull(placeShape), plan: orNull(featureShape), reopened: flag, feature_missing: flag,
  maybe_same_as: listOf(count), merged_into: orNull(count), last_check: orNull(checkShape),
  sighting_count: count, run_count: count, created_at: orNull(text), updated_at: orNull(text)
})

const sourceShape = shape({
  kind: text, run_id: optionalText, finding: optionalText, name: optionalText, their_number: optionalCount,
  their_item: optionalText, epic: optionalText, feature: optionalText, roadmap: optionalText, item: optionalText
})
const sightingShape = shape({
  at: orNull(text), source: sourceShape, how: text, title: optionalText, description: optionalText, impact: optionalText
})
const resolutionShape = shape({
  kind: text, commit: optionalText, reason: optionalText, note: optionalText, feature: orElse(orNull(featureShape), null)
})
const historyShape = shape({
  at: orNull(text), by: optionalText, action: text, from: optionalText, to: optionalText, note: optionalText,
  prior_resolution: orElse(orNull(resolutionShape), null)
})
const itemShape = shape({
  item: text, project_id: text, number: count, type: text, type_sure: flag, impact: text, title: text, state: text,
  description: text, consequence: text, place: orNull(placeShape), plan: orNull(featureShape), resolution: orNull(resolutionShape),
  reopened: flag, feature_missing: flag, maybe_same_as: listOf(count), merged_into: orNull(count), merged_from: listOf(text),
  last_check: orNull(checkShape), sightings: listOf(sightingShape), history: listOf(historyShape),
  created_at: orNull(text), updated_at: orNull(text)
})

const changesShape = shape({
  project_id: text, checkable: flag, reason: orNull(text), commit: orNull(text),
  items: listOf(shape({ item: text, status: text, new_path: orNull(text), new_line: orNull(count), uncommitted: flag }))
})

const trailRow = shape({
  item: text, title: text, impact: text, type: text, state: text, place: orNull(placeShape), did: text,
  commit: optionalText, why: optionalText, result: optionalText, finding: optionalText, times: optionalCount
})
const trailShape = shape({
  project_ids: listOf(text), planned: listOf(trailRow), filed: listOf(trailRow), seen: listOf(trailRow), problem: optionalText
})

const summary = {
  id: text, kind: text, sender: orNull(text), state: text, read_by: listOf(text), by: text, revision: count,
  rows: count, done: count, to_decide: count, created_at: text, updated_at: text
}
const damagedShape = shape({ id: text, state: text, problem: text })
const proposalsShape = shape({ project_id: text, proposals: listOf(either(shape(summary), damagedShape)) })

const offerShape = shape({ do: text, impact: optionalText, item: optionalText, reason: optionalText })
const doneShape = shape({ did: text, item: orNull(text), commit: orNull(text) })
const choiceKeys = {
  row: text, label: text, needs: listOf(text), offers: listOf(offerShape), default: orNull(offerShape),
  decision: orNull(offerShape), done: orNull(doneShape)
}
const briefKeys = { item: text, title: text, state: text, impact: text, place: orNull(placeShape) }
const verdictShape = shape({
  match: orElse(orNull(shape({ is: text, item: optionalText, why: optionalText })), null),
  fix: orElse(orNull(checkShape), null), check: orElse(orNull(checkShape), null)
})
const entryShape = shape({
  entry: count, text, title: text, note: orNull(text), ticked: flag, their_number: orNull(count), their_item: orNull(text),
  here: orNull(shape({ ...briefKeys, by: text })), maybe: listOf(shape(briefKeys)), differs: listOf(text), elsewhere: orNull(text),
  verdict: orNull(verdictShape), new: orNull(shape({ title: text, type: text, type_sure: flag, impact: text })),
  remark: orNull(text), ...choiceKeys
})
const groupShape = shape({
  group: text, title: text, type: text, impact: text, place: orNull(placeShape), description: orElse(orNull(text), null),
  consequence: orElse(orNull(text), null), runs: count, problems: count, check: orNull(checkShape), reason: orNull(text),
  same_as: orNull(text), ...choiceKeys
})
const comparisonShape = shape({
  ...summary, project_id: text, commit: orNull(text), source: shape({ name: orNull(text), form: text, removed_characters: count }),
  entries: listOf(entryShape), other_lines: listOf(shape({ text }))
})
const fillShape = shape({ ...summary, project_id: text, past_runs: count, groups: listOf(groupShape) })

const pastRunsShape = shape({ project_id: text, runs: count, problems: count, groups: count })

export type BacklogImpact = 'critical' | 'high' | 'medium' | 'low'
export type BacklogPlace = Taken<typeof placeShape>
export type BacklogCheck = Taken<typeof checkShape>
export type GoodCounts = Taken<typeof goodCounts>
export type ProjectCounts = GoodCounts | Taken<typeof brokenCounts>
export type WaitingProposal = Taken<typeof waitingShape>
export type BacklogRow = Taken<typeof rowShape>
export type BacklogItem = Taken<typeof itemShape>
export type BacklogSighting = Taken<typeof sightingShape>
export type BacklogHistory = Taken<typeof historyShape>
export type BacklogChanges = Taken<typeof changesShape>
export type TrailRow = Taken<typeof trailRow>
export type BacklogTrail = Taken<typeof trailShape>
export type DamagedProposal = Taken<typeof damagedShape>
export type ProposalSummary = Taken<typeof proposalsShape>['proposals'][number]
export type Offer = Taken<typeof offerShape>
export type CompareEntry = Taken<typeof entryShape>
export type FillGroup = Taken<typeof groupShape>
export type Comparison = Taken<typeof comparisonShape>
export type FirstFill = Taken<typeof fillShape>
export type BacklogProposal = Comparison | FirstFill
export type PastRuns = Taken<typeof pastRunsShape>

const known = <T>(take: Take<T>) => (data: unknown): T | null => {
  try {
    return take(data)
  } catch {
    return null
  }
}

export const asBacklogCounts = known((data: unknown) => shape({ projects: listOf(either(goodCounts, brokenCounts)) })(data).projects)
export const asBacklogList = known((data: unknown) => shape({ items: listOf(rowShape) })(data).items)
/** `show` answers with a list, also for one item. */
export const asBacklogItem = known((data: unknown) => firstOf(shape({ items: listOf(itemShape) })(data).items))
export const asBacklogChanges = known(changesShape)
export const asBacklogTrail = known(trailShape)
export const asBacklogProposals = known((data: unknown) => proposalsShape(data).proposals)
export const asBacklogProposal = known<BacklogProposal>((data) => (shape({ kind: text })(data).kind === 'fill' ? fillShape(data) : comparisonShape(data)))
export const asPastRuns = known(pastRunsShape)

export function isFill(proposal: BacklogProposal): proposal is FirstFill {
  return proposal.kind === 'fill'
}

export function hasProblem(counts: ProjectCounts): counts is Extract<ProjectCounts, { problem: string }> {
  return 'problem' in counts
}

export function isDamaged(proposal: ProposalSummary): proposal is DamagedProposal {
  return 'problem' in proposal
}

/** What a read of the backlog came to. */
export type BacklogRead<T> =
  | { state: 'ok'; data: T }
  | { state: 'unavailable' }
  | { state: 'not_found'; message: string }
  | { state: 'invalid'; message: string }
  | { state: 'error'; message: string }

/** The run or the feature whose items are asked for. */
export type TrailOf = { run: string } | { epic: string; feature: string }

/** The reads of the bridge; none of them writes, and none is for a bot. */
export interface BacklogApi {
  counts(): Promise<BacklogRead<ProjectCounts[]>>
  list(project: string): Promise<BacklogRead<BacklogRow[]>>
  item(name: string): Promise<BacklogRead<BacklogItem>>
  changes(project: string, items: string[]): Promise<BacklogRead<BacklogChanges>>
  trail(of: TrailOf): Promise<BacklogRead<BacklogTrail>>
  proposals(project: string): Promise<BacklogRead<ProposalSummary[]>>
  proposal(project: string, id: string): Promise<BacklogRead<BacklogProposal>>
  pastRuns(project: string): Promise<BacklogRead<PastRuns>>
}
