import { useLayoutEffect, useRef, type RefObject } from 'react'

/** A control that is disabled while its command runs, or taken away, drops the focus to the page behind. The dialog holds it, and gives it back to a control that works again. */
export function useDialogFocus(dialog: RefObject<HTMLElement | null>): void {
  const from = useRef<HTMLElement | null>(null)

  useLayoutEffect(() => {
    const box = dialog.current
    const active = document.activeElement
    if (box && active === box && from.current?.matches(':disabled')) return
    const back = from.current
    from.current = null
    if (!box) return
    if (active === box) {
      if (back?.isConnected) back.focus()
    } else if (active === null || active === document.body || active.matches(':disabled')) {
      if (active instanceof HTMLElement && box.contains(active)) from.current = active
      box.focus({ preventScroll: true })
    }
  })
}
