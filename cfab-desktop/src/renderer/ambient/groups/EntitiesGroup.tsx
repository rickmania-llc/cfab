// The palette's Entities section: a debounced keyword search of the knowledge, plus planning entities and factory runs,
// which the index does not keep up to date and which are therefore matched here. A degraded search shows a hint.
import { useEffect, useMemo, useState } from 'react'
import { KNOWLEDGE_QUERY_LIMIT, knowledgeEntities, planningEntities, type PaletteEntity } from '../../../shared/paletteEntities'
import type { EntityRef } from '../../../shared/entity'
import type { Epic } from '../../../shared/types/planning'
import type { FactoryRunSummary } from '../../../shared/types/factory'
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

interface SearchAnswer {
  query: string
  entities: readonly PaletteEntity[]
  hint: string | null
}

export interface EntitiesGroupProps {
  query: string
  activeRowId: string | null
  onRowsChange: (rows: PaletteRow[]) => void
  onOpenEntity: (ref: EntityRef, label: string) => void
}

export function EntitiesGroup({ query, activeRowId, onRowsChange, onOpenEntity }: EntitiesGroupProps) {
  const trimmed = query.trim()
  const [epics, setEpics] = useState<readonly Epic[] | null>(null)
  const [runs, setRuns] = useState<readonly FactoryRunSummary[]>([])
  const [answer, setAnswer] = useState<SearchAnswer | null>(null)

  // Read once for as long as something is typed, and matched below, so that these rows never lag behind the text.
  useEffect(() => {
    let cancelled = false
    void readEpics()
      .catch(() => [])
      .then((read) => {
        if (!cancelled) setEpics(read)
      })
    void getRuns()
      .then((read) => {
        if (!cancelled) setRuns(read.runs)
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!trimmed) return
    let cancelled = false
    const answerWith = (entities: PaletteEntity[], hint: string | null): void => {
      if (!cancelled) setAnswer({ query: trimmed, entities, hint })
    }
    const timer = window.setTimeout(() => {
      // Without `allowDeepSearch` the query always runs in keyword mode. Keep it so: the other modes are too slow
      // for typeahead.
      void window.cfab.cli
        .query(trimmed, { mode: 'keyword', limit: KNOWLEDGE_QUERY_LIMIT })
        .then((result) => {
          if (result.degraded) answerWith([], result.degraded_reason ?? 'Entity index unavailable')
          else answerWith(knowledgeEntities(result.results), null)
        })
        .catch(() => answerWith([], 'Search unavailable'))
    }, DEBOUNCE_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [trimmed])

  // An answer to an earlier text is not shown: Enter would open what no longer matches.
  const current = answer?.query === trimmed ? answer : null
  const hint = current?.hint ?? null
  const isLoading = current === null || epics === null

  // Memoized: a new array on every render would make `onRowsChange` loop without end.
  const rows = useMemo((): PaletteRow[] => {
    const needle = trimmed.toLowerCase()
    const runEntities = runs
      .filter((run) => run.run_id.toLowerCase().includes(needle) || run.project_name.toLowerCase().includes(needle))
      .map((run): PaletteEntity => ({
        id: `run:${run.run_id}`,
        label: run.run_id,
        breadcrumb: `${run.project_name} › ${run.status}`,
        ref: { entityType: 'run', ref: { run: run.run_id } }
      }))
    return [...planningEntities(epics ?? [], trimmed), ...(trimmed ? runEntities : []), ...(current?.entities ?? [])].map(
      ({ id, label, breadcrumb, ref }) => ({ id, label, breadcrumb, onActivate: () => onOpenEntity(ref, label) })
    )
  }, [epics, runs, current, trimmed, onOpenEntity])

  useEffect(() => {
    onRowsChange(rows)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows])

  if (!trimmed) return null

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
