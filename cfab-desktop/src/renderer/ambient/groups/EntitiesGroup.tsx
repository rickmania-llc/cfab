// EntitiesGroup (RD d14-ambient-layer R2/R4, grail C4/C8; plan pin 3) -- the
// palette's Entities section: keyword-mode-only `cli.query` (D:5), NEVER
// semantic/hybrid on the typeahead path, debounced ~150-250ms. Each knowledge/
// planning row's document-open target is resolved the same way the feed (R1)
// and every D:10-D:13 panel already do -- `resolveEntityRef` (D:8) over the
// result row's own store-relative `path` -- so this group never re-derives
// its own entity-shape mapping from the raw `entity_type`/`epic`/`slug`
// fields.
//
// Capability-gating note: D:5's `cli.capabilities()` probe only covers the
// mutate-style verbs in `verbMap.ts` (no entry represents "the entity search
// index/facet exists"). The live, honest signal for "D:1's entity index is
// absent" is the search response's OWN `degraded`/`degraded_reason` fields
// (`envelope.ts` parses these straight from the CLI's JSON) -- so this group
// gates on the QUERY RESULT's degraded flag rather than a capability-map
// entry that does not exist for this facet. Same graceful-degrade contract
// either way: an "index unavailable" hint, never a broken row.
//
// R4 coverage closeout: a factory run is a navigator-openable entity
// (D:12's `run-monitor`) that `cli.query`'s entity-type facet does not (and,
// per `CliQueryEntityType`, structurally cannot today) cover, and
// `resolveEntityRef` explicitly documents the bare `factory/runs/{run}/*`
// bookkeeping path as un-invertible by a pure path resolver. Rather than
// leave every run unreachable from the palette, this group ALSO matches the
// query against `store.getRuns()` (D:3, already-executed, no D:1 dependency)
// client-side and opens a match directly via the `run` `EntityRef` -- this
// half of the group never depends on the entity-index degrade above.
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
      // Reset-on-change (the query cleared), not state derived from props --
      // same exception class as `CommandPalette.tsx`'s own picker-reset effects.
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

      // Runs: a plain client-side substring match over the already-read
      // `store.getRuns()` list -- no CLI spawn, no D:1 dependency, never
      // subject to the entity-index degrade below.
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

      // Hard-restricted to keyword mode -- `allowDeepSearch` is omitted, so
      // `CliInvoker.query` FORCES `--mode keyword` regardless of any `mode`
      // passed here (D:5 R6's structural typeahead gate). Never issue a
      // semantic/hybrid query on this path.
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

  // Memoized -- a fresh `[...a, ...b]` literal every render would give
  // `onRowsChange` a new array identity even when neither underlying state
  // changed, re-triggering the parent's `setEntitiesRows` (and this
  // component's own re-render) every tick: an unbounded render loop.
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
