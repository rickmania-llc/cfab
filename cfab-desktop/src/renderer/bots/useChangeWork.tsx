import { useState, type ReactNode } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { ChangeWork } from './ChangeWork'

export function useChangeWork(): { requestChange: (bot: SessionInfo) => void; dialog: ReactNode } {
  const [bot, setBot] = useState<SessionInfo | null>(null)
  return {
    // A menu gives the focus back when it closes, which would take it from the field again.
    requestChange: (wanted) => void setTimeout(() => setBot(wanted), 0),
    dialog: bot && <ChangeWork key={bot.id} bot={bot} onClose={() => setBot(null)} />
  }
}
