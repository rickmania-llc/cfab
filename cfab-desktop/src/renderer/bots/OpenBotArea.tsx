import { useEffect, useRef, type ReactNode } from 'react'
import { OpenBotView } from './OpenBotView'
import { giveFocusBack, useOpenBotStore } from './openBotStore'

/** The pages stay mounted and keep their size under the open bot, so they are as they were when the user goes back. */
export function OpenBotArea({ children }: { children: ReactNode }) {
  const id = useOpenBotStore((state) => state.id)
  const wasOpen = useRef(false)
  useEffect(() => {
    if (wasOpen.current && id === null) giveFocusBack()
    wasOpen.current = id !== null
  }, [id])
  return (
    <div className="cfab-open-bot-area">
      <div className="cfab-open-bot-area__pages" inert={id !== null}>{children}</div>
      {id !== null && <OpenBotView key={id} id={id} />}
    </div>
  )
}
