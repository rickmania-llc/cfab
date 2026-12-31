import { useEffect, useLayoutEffect, useRef, type FocusEvent, type RefObject } from 'react'
import { isDialogAbove } from '../terminal/modalActive'

export interface KeptFocus<T extends HTMLElement> {
  ref: RefObject<T | null>
  onFocus: () => void
  onBlur: (event: FocusEvent<T>) => void
}

const isInDialog = (at: EventTarget | null): boolean => at instanceof Element && at.closest('[aria-modal="true"]') !== null

/** When a change takes away or disables what has the focus, it goes to the `home` inside, else to the part itself, so that the keys still work. */
export function useKeptFocus<T extends HTMLElement>(home = '[data-focus-home]'): KeptFocus<T> {
  const ref = useRef<T>(null)
  const hasFocus = useRef(false)

  useLayoutEffect(() => {
    const active = document.activeElement
    const isLost = active === null || active === document.body || active.matches(':disabled')
    if (!hasFocus.current || !isLost || isDialogAbove()) return
    const place = ref.current?.querySelector<HTMLElement>(home) ?? ref.current
    place?.focus({ preventScroll: true })
  })

  // After a dialog the focus can go on to another part of the app, which this part does not see as a blur of its own.
  useEffect(() => {
    const look = ({ target }: globalThis.FocusEvent): void => {
      if (!isInDialog(target) && !ref.current?.contains(target as Node)) hasFocus.current = false
    }
    document.addEventListener('focusin', look)
    return () => document.removeEventListener('focusin', look)
  }, [])

  return {
    ref,
    onFocus: () => { hasFocus.current = true },
    // Not a leave of the user's: the window lost the focus, a button was disabled, or a dialog opened, which can end without a control to go back to.
    onBlur: ({ relatedTarget, target, currentTarget }) => {
      if (relatedTarget === null && (document.activeElement === target || target.matches(':disabled') || isInDialog(target))) return
      hasFocus.current = currentTarget.contains(relatedTarget) || isInDialog(relatedTarget)
    }
  }
}
