// The marked items of a backlog. They live apart from the filter, so an item that is hidden stays marked.

import type { BacklogRow } from '../backlogShapes'
import { standing } from './backlogRows'

export function headBox(shown: readonly string[], marks: readonly string[]): 'on' | 'mixed' | 'off' {
  const marked = shown.filter((item) => marks.includes(item)).length
  if (marked === 0) return 'off'
  return marked === shown.length ? 'on' : 'mixed'
}

const withAll = (marks: readonly string[], items: readonly string[]): string[] => [...new Set([...marks, ...items])]

/** The marks after a key on the row at *at*, or null for a key that marks nothing. */
export function marksAfter(
  { key, isShift, isCommand }: { key: string; isShift: boolean; isCommand: boolean }, at: number, shown: readonly string[], marks: readonly string[]
): string[] | null {
  const item = shown[at]
  if (item === undefined) return null
  if (isCommand) return key.toLowerCase() === 'a' ? withAll(marks, shown) : null
  if (key === ' ') return marks.includes(item) ? marks.filter((each) => each !== item) : [...marks, item]
  if (!isShift || (key !== 'ArrowDown' && key !== 'ArrowUp')) return null
  return withAll(marks, [item, shown[key === 'ArrowDown' ? at + 1 : at - 1] ?? item])
}

/** An item that was joined into another one, or that is not there any more, is not marked any longer. */
export function marksLeft(marks: readonly string[], rows: readonly BacklogRow[]): readonly string[] {
  const names = new Set(standing(rows).map(({ item }) => item))
  const left = marks.filter((item) => names.has(item))
  return left.length === marks.length ? marks : left
}
