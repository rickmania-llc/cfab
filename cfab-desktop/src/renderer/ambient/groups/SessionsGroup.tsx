// The palette's Sessions section: live sessions to jump to, and the new-session choices, which live here rather than
// in the action registry because they spawn a session and have no CLI verb.
import { useEffect, useMemo } from 'react'
import { useTerminalSessions } from '../../hooks/useTerminal'
import { useOpenTerminal, useResumeTerminal, TERMINAL_SPAWN_OPTIONS } from '../../hooks/useOpenTerminal'
import { AGENT_TYPE_LABELS } from '../../terminal/agentTypeIcon'
import { sessionLabel } from '../../terminal/sessionLabel'
import { StatusBadge, toastCliError } from '../../components/shared'
import { PaletteRowView, type PaletteRow } from '../CommandPalette'

export interface SessionsGroupProps {
  query: string
  activeRowId: string | null
  onRowsChange: (rows: PaletteRow[]) => void
  onClosePalette: () => void
}

export function SessionsGroup({ query, activeRowId, onRowsChange, onClosePalette }: SessionsGroupProps) {
  const { sessions } = useTerminalSessions()
  const resumeTerminal = useResumeTerminal()
  const openTerminal = useOpenTerminal()

  const rows: PaletteRow[] = useMemo(() => {
    const needle = query.trim().toLowerCase()

    const sessionRows: PaletteRow[] = sessions
      .filter((session) => session.state !== 'exited')
      .filter((session) => !needle || sessionLabel(session).toLowerCase().includes(needle))
      .map((session) => ({
        id: `session:${session.id}`,
        label: sessionLabel(session),
        breadcrumb: AGENT_TYPE_LABELS[session.agentType],
        rightSlot: <StatusBadge status={session.state} showIcon={false} />,
        onActivate: () => {
          resumeTerminal(session.id)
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
        void openTerminal(option.agentType === 'shell'
          ? { agentType: 'shell' }
          : { agentType: option.agentType, intent: option.intent! }).catch(
          (err: unknown) => toastCliError({ message: err instanceof Error ? err.message : String(err) })
        )
      }
    }))

    return [...sessionRows, ...spawnRows]
  }, [sessions, query, resumeTerminal, onClosePalette, openTerminal])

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
