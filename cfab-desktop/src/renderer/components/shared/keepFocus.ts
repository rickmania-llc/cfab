import type { MouseEvent } from 'react'

/** For a dialog's overlay: a press beside the dialog would give the focus to a focusable part of the page behind it. */
export function keepFocus(event: MouseEvent): void {
  if (event.target === event.currentTarget) event.preventDefault()
}
