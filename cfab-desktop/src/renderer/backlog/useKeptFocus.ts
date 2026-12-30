import { useLayoutEffect, useRef, type FocusEvent, type RefObject } from 'react'
import { isDialogAbove } from '../terminal/modalActive'

export interface KeptFocus<T extends HTMLElement> {
  ref: RefObject<T | null>
  onFocus: () => void
  onBlur: (event: FocusEvent<T>) => void
}

/** When a change takes away or disables what has the focus, it goes to the `data-focus-home` inside, else to the part itself, so that the keys still work. */
export function useKeptFocus<T extends HTMLElement>(): KeptFocus<T> {
  const ref = useRef<T>(null)
  const hasFocus = useRef(false)

  useLayoutEffect(() => {
    const active = document.activeElement
    const isLost = active === null || active === document.body || active.matches(':disabled')
    if (!hasFocus.current || !isLost || isDialogAbove()) return
    const home = ref.current?.querySelector<HTMLElement>('[data-focus-home]') ?? ref.current
    home?.focus({ preventScroll: true })
  })

  return {
    ref,
    onFocus: () => { hasFocus.current = true },
    // Not a leave of the user's: the window lost the focus, or a button was disabled while its dialog waits.
    onBlur: ({ relatedTarget, target, currentTarget }) => {
      if (relatedTarget === null && (document.activeElement === target || target.matches(':disabled, [aria-modal="true"] *'))) return
      hasFocus.current = currentTarget.contains(relatedTarget)
    }
  }
}
