import { useEffect, useRef, useState, type FocusEvent, type RefObject } from 'react'
import { isStripBusy, strip, stripHeld, type StripGroup } from '../../shared/bots/crew'
import { STRIP_POINTER_RESTS_MS } from '../../shared/sessionLimits'
import { useSessions } from './botsStore'

export interface Strip {
  groups: StripGroup[]
  /** For the element of the bar. */
  handlers: {
    onPointerMove: () => void
    onFocus: (event: FocusEvent) => void
    onBlur: () => void
  }
}

const orderOf = (groups: readonly StripGroup[]): string => JSON.stringify(groups.map(({ sessions }) => sessions.map(({ id }) => id)))

/** The faces of the right bar, in an order that holds still while the user is busy there. */
export function useStrip(bar: RefObject<HTMLElement | null>, isMenuOpen: boolean): Strip {
  const sessions = useSessions()
  const [pointer, setPointer] = useState<{ movedAt: number | null; now: number }>({ movedAt: null, now: 0 })
  const [hasFocus, setHasFocus] = useState(false)
  const movedAt = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  const now = strip(sessions)
  const [shown, setShown] = useState(now)
  const isBusy = isStripBusy({ pointerMovedAt: pointer.movedAt, hasFocus, isMenuOpen }, pointer.now)
  const groups = isBusy ? stripHeld(shown, now) : now
  if (orderOf(groups) !== orderOf(shown)) setShown(groups)

  useEffect(() => () => clearTimeout(timer.current), [])

  // A face can leave with the focus, and then nothing tells that it is gone.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (!bar.current?.contains(document.activeElement)) setHasFocus(false)
  }, [bar, sessions])

  /** A pointer that rests sends nothing, so time has to end this. It looks once for many moves. */
  function lookAgain(): void {
    const at = Date.now()
    setPointer({ movedAt: movedAt.current, now: at })
    const left = movedAt.current + STRIP_POINTER_RESTS_MS - at
    timer.current = left > 0 ? setTimeout(lookAgain, left) : undefined
  }

  return {
    groups,
    handlers: {
      onPointerMove: () => {
        movedAt.current = Date.now()
        if (timer.current === undefined) lookAgain()
      },
      // A face that was clicked keeps the focus too, and would hold the order until the next click elsewhere.
      onFocus: ({ target }) => setHasFocus(target.matches(':focus-visible')),
      onBlur: () => setHasFocus(false)
    }
  }
}
