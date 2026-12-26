// The palette's Actions section: the action registry filtered by the query. An action with a CLI verb is
// disabled with a hint when the capability probe says the verb is missing; an action without one is always listed.
import { useEffect, useMemo } from 'react'
import { useCliCapabilities } from '../../hooks/useCliCapabilities'
import { ACTION_REGISTRY, type ActionDefinition } from '../actionRegistry'
import { PaletteRowView, type PaletteRow } from '../CommandPalette'

export interface ActionsGroupProps {
  query: string
  activeRowId: string | null
  onRowsChange: (rows: PaletteRow[]) => void
  onRunAction: (action: ActionDefinition) => void
}

export function ActionsGroup({ query, activeRowId, onRowsChange, onRunAction }: ActionsGroupProps) {
  const { capabilities } = useCliCapabilities()

  const rows: PaletteRow[] = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return ACTION_REGISTRY.filter((action) => !needle || action.label.toLowerCase().includes(needle)).map(
      (action) => {
        const entry = action.verb ? capabilities?.[action.verb] : undefined
        // No capability entry yet (probe still loading, or an entry this
        // installed binary's `--help` probe hasn't classified) degrades to
        // "unknown -> available" rather than hiding every action before the
        // very first probe resolves -- `entry === undefined` while
        // `capabilities` itself is already loaded means the probe legitimately
        // found no such verb registered, which the `false` fallback below
        // still correctly disables.
        const available = !action.verb || capabilities === null ? true : (entry?.available ?? false)
        const row: PaletteRow = {
          id: `action:${action.id}`,
          label: action.label,
          destructive: action.destructive,
          disabled: !available,
          hint: available ? undefined : `${action.verb} — CLI verb not yet available`,
          onActivate: () => onRunAction(action)
        }
        return row
      }
    )
  }, [query, capabilities, onRunAction])

  useEffect(() => {
    onRowsChange(rows)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows])

  if (!query.trim()) return null

  return (
    <div className="cfab-palette-group">
      <div className="cfab-palette-group__header">Actions</div>
      {rows.length === 0 && <div className="cfab-palette-group__hint">No matches</div>}
      {rows.map((row) => (
        <PaletteRowView key={row.id} row={row} active={row.id === activeRowId} />
      ))}
    </div>
  )
}

export default ActionsGroup
