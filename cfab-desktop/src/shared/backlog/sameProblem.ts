// Two items that may be the same problem. The pointer stands in one of the two only, as the filing left it.

import type { BacklogRow } from '../backlogShapes'
import { standing } from './backlogRows'

export type Pair = readonly [BacklogRow, BacklogRow]

const isLive = ({ state }: BacklogRow): boolean => state === 'open' || state === 'planned'
const pointsTo = (one: BacklogRow, other: BacklogRow): boolean => one.maybe_same_as.includes(other.number)
const planOf = ({ plan }: BacklogRow): string | null => plan && `${plan.epic}/${plan.feature}`

/** The pairs that wait for a decision, each once, as the CLI counts them. */
export function pairsOf(rows: readonly BacklogRow[]): Pair[] {
  const live = new Map(standing(rows).filter(isLive).map((row) => [row.number, row]))
  const pairs: Pair[] = []
  for (const row of live.values()) {
    for (const number of row.maybe_same_as) {
      const other = live.get(number)
      if (!other || other === row || (pointsTo(other, row) && other.number > row.number)) continue
      pairs.push([row, other])
    }
  }
  return pairs
}

/** The numbers that a row may be the same as, whichever of the two holds the pointer. */
export function partnersOf(row: BacklogRow, pairs: readonly Pair[]): number[] {
  return pairs.flatMap(([one, other]) => (one.item === row.item ? [other.number] : other.item === row.item ? [one.number] : [])).sort((one, other) => one - other)
}

const isBefore = (one: BacklogRow, other: BacklogRow): boolean => {
  const weight = ({ state }: BacklogRow): number => (state === 'planned' ? 0 : state === 'open' ? 1 : 2)
  return weight(one) - weight(other) < 0 || (weight(one) === weight(other) && one.number < other.number)
}

/** Which one stays when the two are made one: the planned one, else the open one, else the lower number. */
export function joinOf([one, other]: Pair): { item: string; into: string; stays: number } {
  const [stays, goes] = isBefore(one, other) ? [one, other] : [other, one]
  return { item: goes.item, into: stays.item, stays: stays.number }
}

/** Why the two cannot be made one, or null. */
export function whyNotOne([one, other]: Pair): string | null {
  const plans = [planOf(one), planOf(other)]
  if (plans[0] === null || plans[1] === null || plans[0] === plans[1]) return null
  return `Item ${one.number} is planned for ${plans[0]} and item ${other.number} for ${plans[1]}. Take one of them out of its feature first.`
}

/** The changes that say the two are different: the pointer is taken from each side that has it. */
export function differentChanges([one, other]: Pair): { item: string; notSameAs: string[] }[] {
  return ([[one, other], [other, one]] as const)
    .filter(([holder, partner]) => pointsTo(holder, partner))
    .map(([holder, partner]) => ({ item: holder.item, notSameAs: [partner.item] }))
}
