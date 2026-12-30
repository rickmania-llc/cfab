import type { MouseEvent } from 'react'

/** True for a click on the row itself: a control in it has an act of its own, and text can be picked out to copy it. */
export function isOnRow(event: MouseEvent<HTMLElement>): boolean {
  const isOnControl = event.target instanceof Element && event.target.closest('button, input, select, a, .cfab-backlog-fill__more') !== null
  return !isOnControl && (window.getSelection()?.isCollapsed ?? true)
}
