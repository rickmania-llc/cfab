// What the page Bots is asked to show from elsewhere. It is not part of the saved layout.
import { create } from 'zustand'

interface CrewState {
  query: string
  /** The bot to lead the eye to; taken away once that is done. */
  wanted: string | null
  setQuery: (query: string) => void
  /** Clears the search, which could hide the bot. */
  want: (id: string | null) => void
}

export const useCrewStore = create<CrewState>((set) => ({
  query: '',
  wanted: null,
  setQuery: (query) => set({ query }),
  want: (wanted) => set(wanted === null ? { wanted } : { wanted, query: '' })
}))
