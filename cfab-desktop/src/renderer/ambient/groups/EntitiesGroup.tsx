// The palette's Entities section: a debounced keyword search of the knowledge, plus planning entities and factory runs,
// which the index does not keep up to date and which are therefore matched here. A degraded search shows a hint.
import { useEffect, useMemo, useState } from 'react'
import { knowledgeEntities, planningEntities, type PaletteEntity } from '../../../shared/paletteEntities'
import type { EntityRef } from '../../../shared/entity'
import type { Epic } from '../../../shared/types/planning'
import { getRuns } from '../../factory/factoryApi'
import { getEpic, getEpics } from '../../planning/planningStore'
import { PaletteRowView, type PaletteRow } from '../CommandPalette'

const DEBOUNCE_MS = 200

/** An epic that cannot be read is left out, so that it does not hide the others. */
async function readEpics(): Promise<Epic[]> {
  const { epics } = await getEpics()
  const read = await Promise.all(epics.map(({ slug }) => getEpic(slug).catch(() => null)))
  return read.filter((epic) => epic !== null)
}

export interface EntitiesGroupProps {
  query: string
  activeRowId: string | null
  onRowsChange: (rows: PaletteRow[]) => void
  onOpenEntity: (ref: EntityRef, label: string) => void
}

export function EntitiesGroup({ query, activeRowId, onRowsChange, onOpenEntity }: EntitiesGroupProps) {
  const [searchRows, setSearchRows] = useState<PaletteRow[]>([])
  const [planningRows, setPlanningRows] = useState<PaletteRow[]>([])
  const [runRows, setRunRows] = useState<PaletteRow[]>([])
  const [hint, setHint] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(false)

  useEffect(() => {
    const trimmed = query.trim()
    if (!trimmed) {
      // Reset when the query is cleared.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSearchRows([])
      setPlanningRows([])
      setRunRows([])
      setHint(null)
      setIsLoading(false)
      return
    }
    let cancelled = false
    setIsLoading(true)
    const timer = window.setTimeout(() => {
      const needle = trimmed.toLowerCase()
      const toRow = ({ id, label, breadcrumb, ref }: PaletteEntity): PaletteRow => ({
        id, label, breadcrumb, onActivate: () => onOpenEntity(ref, label)
      })

      void readEpics()
        .then((epics) => {
          if (!cancelled) setPlanningRows(planningEntities(epics, trimmed).map(toRow))
        })
        .catch(() => {
          if (!cancelled) setPlanningRows([])
        })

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
          setSearchRows(knowledgeEntities(result.results).map(toRow))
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
  const rows = useMemo(() => [...planningRows, ...runRows, ...searchRows], [planningRows, runRows, searchRows])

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
