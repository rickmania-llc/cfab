import { useCallback, useLayoutEffect, useRef, type RefObject } from 'react'

/**
 * A control that is disabled while its command runs, or taken away, drops the focus to the page behind. The dialog holds it, and gives it back to a control that works again.
 * The answer says whether the dialog holds it now, for a dialog where Enter would mean more than it did on that control.
 */
export function useDialogFocus(dialog: RefObject<HTMLElement | null>): () => boolean {
  const from = useRef<HTMLElement | null>(null)
  const wasOpen = useRef(false)
  const isHeld = useRef(false)

  useLayoutEffect(() => {
    const box = dialog.current
    const isOpening = box !== null && !wasOpen.current
    wasOpen.current = box !== null
    const active = document.activeElement
    if (box && active === box && from.current?.matches(':disabled')) return
    const back = from.current
    from.current = null
    // What closes as the dialog opens gives its own focus back after this, and the dialog has to see that.
    if (!box || isOpening) return
    if (active === box) {
      if (back?.isConnected) back.focus()
    } else if (active === null || active === document.body || active.matches(':disabled')) {
      if (active instanceof HTMLElement && box.contains(active)) from.current = active
      box.focus({ preventScroll: true })
      isHeld.current = true
      box.addEventListener('blur', () => { isHeld.current = false }, { once: true })
    }
  })

  return useCallback(() => isHeld.current, [])
}
