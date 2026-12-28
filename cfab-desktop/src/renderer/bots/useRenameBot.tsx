import { useState, type ReactNode } from 'react'
import { RenameDialog, type RenamedBot } from './RenameDialog'

export function useRenameBot(): { requestRename: (bot: RenamedBot) => void; dialog: ReactNode } {
  const [bot, setBot] = useState<RenamedBot | null>(null)
  return {
    // A menu gives the focus back when it closes, which would take it from the field again.
    requestRename: (wanted) => void setTimeout(() => setBot(wanted), 0),
    dialog: bot && <RenameDialog key={bot.id} bot={bot} onClose={() => setBot(null)} />
  }
}
