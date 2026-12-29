import { useEffect, useState, type RefObject } from 'react'
import { LEAST_SIDE, LEAST_TERMINAL, deskChoiceFrom, deskLayout, type DeskChoice, type DeskLayout } from '../../shared/bots/desk'
import { dragSashHandlers, type DragSashHandlers } from '../workbench/dragSash'

const KEY = 'cfab-desktop-bot-desk'

function readChoice(): DeskChoice {
  try {
    return deskChoiceFrom(window.localStorage.getItem(KEY))
  } catch {
    return deskChoiceFrom(null)
  }
}

/** The room of the desk is that of the pages below it, which is known before the desk is drawn for the first time. */
const roomBelow = (): number => document.querySelector('.cfab-open-bot-area')?.clientWidth ?? window.innerWidth

export interface Desk {
  layout: DeskLayout
  /** Over the terminal, in a window that has no room for both. */
  isOver: boolean
  /** Where the side would begin if the pointer let go now. */
  guide: number | null
  sash: DragSashHandlers
  moveBy: (step: number) => void
  toggle: () => void
}

/** Of *row*, which holds the terminal and what stands beside it. */
export function useDesk(row: RefObject<HTMLDivElement | null>): Desk {
  const [total, setTotal] = useState(roomBelow)
  const [choice, setChoice] = useState(readChoice)
  const [isOver, setIsOver] = useState(false)
  const [guide, setGuide] = useState<number | null>(null)
  const layout = deskLayout(total, choice)

  useEffect(() => {
    if (!row.current) return
    const observer = new ResizeObserver(([entry]) => { if (entry.contentRect.width > 0) setTotal(entry.contentRect.width) })
    observer.observe(row.current)
    return () => observer.disconnect()
  }, [row])

  function choose(next: DeskChoice): void {
    setChoice(next)
    try {
      window.localStorage.setItem(KEY, JSON.stringify(next))
    } catch {
      // It holds until the window closes.
    }
  }

  const maxSize = total - LEAST_TERMINAL
  return {
    layout, isOver: !layout.fits && isOver, guide,
    // The terminal has another size only once the pointer lets go: each size makes the agent draw itself anew.
    sash: dragSashHandlers({
      size: layout.side, minSize: LEAST_SIDE, maxSize, onResize: setGuide,
      onEnd: (width) => {
        setGuide(null)
        choose({ ...choice, width })
      }
    }),
    moveBy: (step) => choose({ ...choice, width: Math.min(maxSize, Math.max(LEAST_SIDE, layout.side + step)) }),
    toggle: () => (layout.fits ? choose({ ...choice, isHidden: !choice.isHidden }) : setIsOver(!isOver))
  }
}
