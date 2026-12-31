// What past runs left behind: the empty page that offers it, and the result before anything is kept.

import type { FillGroup, FirstFill, PastRuns } from '../backlogShapes'
import type { BacklogDecision } from '../types/cli'
import { counted } from './backlogText'

export interface FillOffer {
  text: string
  button: string
  /** Why it cannot be used, or null. */
  why: string | null
}

/** Null when past runs left nothing that is not in the backlog. */
export function fillOffer(past: PastRuns | undefined, isRepositoryHere: boolean): FillOffer | null {
  if (!past || past.runs === 0 || past.groups === 0) return null
  const runs = counted(past.runs, 'past run')
  return {
    text: `Your ${runs} put off ${counted(past.problems, 'problem')}.`, button: `Fill from ${runs}`,
    why: isRepositoryHere ? null : "The project's repository is not on this computer, so nobody could check the problems."
  }
}

const SWITCHES = [
  { kind: 'open', label: 'Still there' }, { kind: 'unsure', label: 'Not sure' }, { kind: 'fixed', label: 'Already fixed' }, { kind: 'dismissed', label: 'Not a problem' }
] as const
export type FillKind = (typeof SWITCHES)[number]['kind']

export const FIRST_SWITCHES: readonly FillKind[] = ['open', 'unsure']

export function fillSwitches(groups: readonly FillGroup[]): { kind: FillKind; label: string; count: number }[] {
  return SWITCHES.map((each) => ({ ...each, count: groups.filter(({ row }) => row === each.kind).length }))
}

export function switched(on: readonly FillKind[], kind: FillKind): FillKind[] {
  return on.includes(kind) ? on.filter((each) => each !== kind) : [...on, kind]
}

/** Groups that no switch stands for, such as one that a bot is still looking at, are always shown. */
export function shownGroups(groups: readonly FillGroup[], on: readonly FillKind[]): FillGroup[] {
  return groups.filter(({ row }) => !SWITCHES.some(({ kind }) => kind === row) || on.some((kind) => kind === row))
}

const becomes = ({ done, decision, default: usual }: FillGroup): string | null => done?.did ?? (decision ?? usual)?.do ?? null

export function isKept(group: FillGroup): boolean {
  const what = becomes(group)
  return what !== null && what !== 'leave_out'
}

const keepOf = ({ offers }: FillGroup): string | null => offers.find((offer) => offer.do !== 'leave_out')?.do ?? null

export const canTick = (group: FillGroup): boolean => !group.done && keepOf(group) !== null

/** Only the groups whose tick is another one afterwards. */
export function tickDecisions(groups: readonly FillGroup[], isTicked: boolean): BacklogDecision[] {
  return groups.filter((group) => canTick(group) && isKept(group) !== isTicked).map((group) => ({ group: group.group, do: isTicked ? keepOf(group) : 'leave_out' }))
}

export function fillFoot(groups: readonly FillGroup[]): string {
  const count = (what: string): number => groups.filter((group) => becomes(group) === what).length
  const [open, fixed, dismissed, left] = ['open', 'fixed', 'dismissed', 'leave_out'].map(count)
  const known = [fixed > 0 ? `${fixed} fixed` : null, dismissed > 0 ? `${dismissed} dismissed` : null].filter(Boolean).join(' and ')
  return [
    `${open} ${open === 1 ? 'is' : 'are'} kept as open.`,
    known && `The ${known} ${fixed + dismissed === 1 ? 'one is' : 'ones are'} kept too, so ${fixed + dismissed === 1 ? 'it is' : 'they are'} not filed again.`,
    left > 0 && `${left} ${left === 1 ? 'is' : 'are'} left out.`
  ].filter(Boolean).join(' ')
}

export function fillHead({ groups, past_runs }: Pick<FirstFill, 'groups' | 'past_runs'>): { title: string; text: string; isChecked: boolean } {
  const problems = groups.reduce((sum, group) => sum + group.problems, 0)
  const waiting = groups.filter(({ needs }) => needs.length > 0).length
  return {
    title: `What ${counted(past_runs, 'past run')} left behind`, isChecked: waiting === 0,
    text: `${counted(problems, 'problem')}, ${groups.length} after putting the same ones together. ${waiting === 0 ? 'All were checked in the code of today.' : `${waiting} not checked yet.`}`
  }
}

/** The word and the reason in the column `Check`. */
export function fillCheck({ row, label, check, reason }: FillGroup, isBeingRead: boolean): string {
  if (row === 'waiting') return isBeingRead ? 'being looked at' : label
  const why = reason ?? (row === 'open' ? null : check?.note)
  return why ? `${label}: ${why}` : label
}
