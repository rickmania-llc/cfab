// SessionsGroup (RD d14-ambient-layer R2/R4, component-catalog §2.3) -- the
// palette's Sessions section: `sessions.list()` rows (agent-type icon +
// label + `StatusBadge`, D:8), sourced via the same `useTerminalSessions`
// hook (D:9) the agents-navigator itself uses (no poll, `session:state`
// push-driven). Enter jumps to that session's terminal-dock tab via
// `useResumeTerminal` (D:9) -- the exact hook `SessionRow.tsx`'s own "Jump
// to terminal" action calls. Degrades to an empty group when D:6's session
// feed is absent (`useTerminalSessions` already degrades to `[]` on a
// rejected `sessions.list()` call).
//
// R4 coverage closeout: the agents-navigator's own QuickActionButton spawn
// group (D:9 R6 -- "New planner/knowledge/factory session" / "Plain shell")
// has no `cli.mutate` verb behind it (it calls `sessions.spawn`, a distinct
// IPC surface Coordination Pin B's verb-string discipline does not govern),
// so it does not belong in `actionRegistry.ts` -- but it is still a
// navigator affordance the palette must not leave unreachable. Reusing
// `TERMINAL_SPAWN_OPTIONS`/`useOpenTerminal` (D:9) verbatim here, rather
// than re-deriving a spawn call, closes that gap under the group it
// actually belongs to.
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
