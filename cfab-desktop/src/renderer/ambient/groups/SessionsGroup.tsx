// The palette's Sessions section: live sessions to jump to, and the new-session choices, which live here rather than
// in the action registry because they spawn a session and have no CLI verb.
import { useEffect, useMemo } from 'react'
import { isBot } from '../../../shared/bots/crew'
import { BotFace } from '../../bots/BotFace'
import { useSessions } from '../../bots/botsStore'
import { openBot } from '../../bots/openBot'
import { useSendBot } from '../../bots/useSendBot'
import { TERMINAL_SPAWN_OPTIONS } from '../../terminal/terminalSpawnOptions'
import { AGENT_TYPE_LABELS } from '../../terminal/agentTypeIcon'
import { StatusBadge, toastCliError } from '../../components/shared'
import { PaletteRowView, type PaletteRow } from '../CommandPalette'

export interface SessionsGroupProps {
  query: string
  activeRowId: string | null
  onRowsChange: (rows: PaletteRow[]) => void
  onClosePalette: () => void
}

export function SessionsGroup({ query, activeRowId, onRowsChange, onClosePalette }: SessionsGroupProps) {
  const sessions = useSessions()
  const sendBot = useSendBot()

  const rows: PaletteRow[] = useMemo(() => {
    const needle = query.trim().toLowerCase()

    const sessionRows: PaletteRow[] = sessions
      .filter((session) => session.state !== 'exited')
      .filter((session) => !needle || session.name.toLowerCase().includes(needle))
      .map((session) => ({
        id: `session:${session.id}`,
        icon: isBot(session) && <BotFace job={session.job} look={session.look} need={session.need} size={18} isHidden />,
        label: session.name,
        breadcrumb: AGENT_TYPE_LABELS[session.agentType],
        rightSlot: <StatusBadge status={session.look} showIcon={false} />,
        onActivate: () => {
          openBot(session.id)
          onClosePalette()
        }
      }))

    const spawnRows: PaletteRow[] = TERMINAL_SPAWN_OPTIONS.filter(
      (option) => !needle || option.label.toLowerCase().includes(needle)
    ).map((option) => ({
      id: `spawn:${option.agentType}`,
      label: option.label,
      hint: 'new session',
      onActivate: () => {
        onClosePalette()
        void sendBot(option.agentType === 'shell'
          ? { agentType: 'shell' }
          : { agentType: option.agentType, intent: option.intent! }).catch(
          (err: unknown) => toastCliError({ message: err instanceof Error ? err.message : String(err) })
        )
      }
    }))

    return [...sessionRows, ...spawnRows]
  }, [sessions, query, onClosePalette, sendBot])

  useEffect(() => {
    onRowsChange(rows)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows])

  if (!query.trim()) return null

  return (
    <div className="cfab-palette-group">
      <div className="cfab-palette-group__header">Sessions</div>
      {rows.length === 0 && <div className="cfab-palette-group__hint">No matches</div>}
      {rows.map((row) => (
        <PaletteRowView key={row.id} row={row} active={row.id === activeRowId} />
      ))}
    </div>
  )
}

export default SessionsGroup
