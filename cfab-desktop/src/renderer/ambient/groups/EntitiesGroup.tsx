// The palette's Entities section: a debounced keyword search of the store, plus factory runs, which the entity index
// does not cover and which are therefore matched here by run id or project name. A degraded search shows a hint.
import { useEffect, useMemo, useState } from 'react'
import { resolveEntityRef } from '../../../shared/resolveEntityRef'
import type { EntityRef } from '../../../shared/entity'
import { getRuns } from '../../factory/factoryApi'
import { PaletteRowView, type PaletteRow } from '../CommandPalette'

const DEBOUNCE_MS = 200

export interface EntitiesGroupProps {
  query: string
  activeRowId: string | null
  onRowsChange: (rows: PaletteRow[]) => void
  onOpenEntity: (ref: EntityRef, label: string) => void
}

export function EntitiesGroup({ query, activeRowId, onRowsChange, onOpenEntity }: EntitiesGroupProps) {
  const [searchRows, setSearchRows] = useState<PaletteRow[]>([])
  const [runRows, setRunRows] = useState<PaletteRow[]>([])
  const [hint, setHint] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(false)

  useEffect(() => {
    const trimmed = query.trim()
    if (!trimmed) {
      // Reset when the query is cleared.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSearchRows([])
      setRunRows([])
      setHint(null)
      setIsLoading(false)
      return
    }
    let cancelled = false
    setIsLoading(true)
    const timer = window.setTimeout(() => {
      const needle = trimmed.toLowerCase()

      void getRuns()
        .then(({ runs }) => {
          if (cancelled) return
          const matches = runs.filter(
            (run) => run.run_id.toLowerCase().includes(needle) || run.project_name.toLowerCase().includes(needle)
          )
          setRunRows(
            matches.map((run) => ({
              id: `run:${run.run_id}`,
              label: run.run_id,
              breadcrumb: `${run.project_name} › ${run.status}`,
              onActivate: () => onOpenEntity({ entityType: 'run', ref: { run: run.run_id } }, run.run_id)
            }))
          )
        })
        .catch(() => {
          if (!cancelled) setRunRows([])
        })

      // Without `allowDeepSearch` the query always runs in keyword mode. Keep it so: the other modes are too slow
      // for typeahead.
      void window.cfab.cli
        .query(trimmed, { mode: 'keyword' })
        .then((result) => {
          if (cancelled) return
          setIsLoading(false)
          if (result.degraded) {
            setHint(result.degraded_reason ?? 'Entity index unavailable')
            setSearchRows([])
            return
          }
          setHint(null)
          const nextRows: PaletteRow[] = []
          for (const item of result.results) {
            const ref = resolveEntityRef(item.path)
            if (!ref) continue
            const breadcrumb = [item.project_id, item.doc_type ?? item.entity_type]
              .filter((part): part is string => Boolean(part))
              .join(' › ')
            nextRows.push({
              id: `entity:${item.path}`,
              label: item.title,
              breadcrumb,
              onActivate: () => onOpenEntity(ref, item.title)
            })
          }
          setSearchRows(nextRows)
        })
        .catch(() => {
          if (cancelled) return
          setIsLoading(false)
          setHint('Search unavailable')
          setSearchRows([])
        })
    }, DEBOUNCE_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [query, onOpenEntity])

  // Memoized: a new array on every render would make `onRowsChange` loop without end.
  const rows = useMemo(() => [...runRows, ...searchRows], [runRows, searchRows])

  useEffect(() => {
    onRowsChange(rows)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows])

  if (!query.trim()) return null

  return (
    <div className="cfab-palette-group">
      <div className="cfab-palette-group__header">Entities</div>
      {hint && <div className="cfab-palette-group__hint">{hint}</div>}
      {!hint && isLoading && rows.length === 0 && <div className="cfab-palette-group__hint">Searching…</div>}
      {!hint && !isLoading && rows.length === 0 && <div className="cfab-palette-group__hint">No matches</div>}
      {rows.map((row) => (
        <PaletteRowView key={row.id} row={row} active={row.id === activeRowId} />
      ))}
    </div>
  )
}

export default EntitiesGroup
