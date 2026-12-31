import { useState } from 'react'

export interface Asked {
  isPending: boolean
  /** The CLI's words when it refused. */
  refused: string | null
  ask: (send: () => Promise<string | null>) => Promise<void>
}

/** For a dialog that stays open with what was typed until the CLI has taken it. */
export function useAsked(onDone: () => void): Asked {
  const [state, setState] = useState<Pick<Asked, 'isPending' | 'refused'>>({ isPending: false, refused: null })
  return {
    ...state,
    ask: async (send) => {
      setState({ isPending: true, refused: null })
      const refused = await send()
      setState({ isPending: false, refused })
      if (refused === null) onDone()
    }
  }
}
