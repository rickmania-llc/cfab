import type { KeyboardEvent } from 'react'
import { ArrowDown, ArrowUp, Factory, Flag } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { RoadmapItem, RoadmapItemsFilter, RoadmapItemsSort, RoadmapView } from '../../../shared/types/roadmap'
import { ROADMAP_STATUSES, columnLabel, roadmapStatusStyle } from '../../../shared/roadmap/roadmapStatus'
import { filterItems, sortItems } from '../../../shared/roadmap/roadmapTable'
import { EntityChip } from '../../components/shared'
import { cx } from '../../components/shared/classNames'
import { RunningAgentIndicator } from '../RunningAgentIndicator'
import { RoadmapStatusPill } from './RoadmapStatusPill'
import './roadmap.css'

export interface RoadmapItemsTableProps {
  epicSlug: string
  view: RoadmapView
  sort: RoadmapItemsSort | undefined
  filter: RoadmapItemsFilter
  onSortChange: (sort: RoadmapItemsSort | undefined) => void
  onFilterChange: (filter: RoadmapItemsFilter) => void
  onSelectItem: (id: string) => void
  onOpenEntity: (ref: EntityRef) => void
}

const COLUMNS: { key: string; label: string }[] = [
  { key: 'id', label: 'ID' },
  { key: 'title', label: 'Title' },
  { key: 'lane', label: 'Lane' },
  { key: 'horizon', label: 'Horizon' },
  { key: 'status', label: 'Status' },
  { key: 'size', label: 'Size' },
  { key: 'feature', label: 'Feature' },
  { key: 'depends_on', label: 'Depends on' }
]

function toggle(values: readonly string[], value: string): string[] {
  return values.includes(value) ? values.filter((entry) => entry !== value) : [...values, value]
}

function Dependencies({ item }: { item: RoadmapItem }) {
  return (
    <span className="cfab-roadmap-table__deps">
      {item.depends_on.map((id) => (
        <span key={`h:${id}`} className={cx(item.blocked_by.includes(id) && 'cfab-roadmap-drawer__blocking')}>
          {id}
        </span>
      ))}
      {item.soft_depends_on.map((id) => (
        <span key={`s:${id}`} className="cfab-roadmap-muted">
          {id} (soft)
        </span>
      ))}
    </span>
  )
}

export function RoadmapItemsTable({ epicSlug, view, sort, filter, onSortChange, onFilterChange, onSelectItem, onOpenEntity }: RoadmapItemsTableProps) {
  const lanes = new Map(view.lanes.map((lane) => [lane.id, lane.name]))
  const rows = sortItems(filterItems(view.items, filter), view.lanes, view.columns, sort)

  function handleSort(column: string): void {
    if (sort?.column !== column) onSortChange({ column, direction: 'asc' })
    else if (sort.direction === 'asc') onSortChange({ column, direction: 'desc' })
    else onSortChange(undefined)
  }

  function sortState(column: string): 'ascending' | 'descending' | 'none' {
    if (sort?.column !== column) return 'none'
    return sort.direction === 'asc' ? 'ascending' : 'descending'
  }

  function sortIcon(column: string) {
    if (sort?.column !== column) return null
    return sort.direction === 'asc' ? <ArrowUp size={11} /> : <ArrowDown size={11} />
  }

  function handleRowKey(event: KeyboardEvent, id: string): void {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onSelectItem(id)
    }
  }

  return (
    <div className="cfab-roadmap-table">
      <div className="cfab-roadmap-table__filters">
        <input
          type="search"
          className="cfab-roadmap-table__search"
          placeholder="Filter by id or title"
          aria-label="Filter by id or title"
          value={filter.text}
          onChange={(event) => onFilterChange({ ...filter, text: event.target.value })}
        />
        {ROADMAP_STATUSES.map((status) => (
          <button
            key={status}
            type="button"
            className={cx('cfab-roadmap-toggle', !filter.statuses.includes(status) && 'cfab-roadmap-toggle--off')}
            aria-pressed={filter.statuses.includes(status)}
            onClick={() => onFilterChange({ ...filter, statuses: toggle(filter.statuses, status) })}
          >
            {roadmapStatusStyle(status).label}
          </button>
        ))}
        {view.lanes.map((lane) => (
          <button
            key={lane.id}
            type="button"
            className={cx('cfab-roadmap-toggle', !filter.lanes.includes(lane.id) && 'cfab-roadmap-toggle--off')}
            aria-pressed={filter.lanes.includes(lane.id)}
            onClick={() => onFilterChange({ ...filter, lanes: toggle(filter.lanes, lane.id) })}
          >
            {lane.name}
          </button>
        ))}
        <label className="cfab-roadmap-table__check">
          <input
            type="checkbox"
            checked={filter.openAsksOnly}
            onChange={(event) => onFilterChange({ ...filter, openAsksOnly: event.target.checked })}
          />
          Open asks only
        </label>
      </div>
      <table className="cfab-roadmap-problems cfab-roadmap-table__grid">
        <thead>
          <tr>
            {COLUMNS.map((column) => (
              <th key={column.key} aria-sort={sortState(column.key)}>
                <button type="button" className="cfab-roadmap-table__sort" onClick={() => handleSort(column.key)}>
                  {column.label}
                  {sortIcon(column.key)}
                </button>
              </th>
            ))}
            <th aria-sort={sortState('markers')}>
              <button type="button" className="cfab-roadmap-table__sort" aria-label="Markers" title="Sort by run and open asks" onClick={() => handleSort('markers')}>
                <Flag size={11} aria-hidden="true" />
                {sortIcon('markers')}
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((item) => (
            <tr key={item.id} tabIndex={0} className="cfab-roadmap-table__row" onClick={() => onSelectItem(item.id)} onKeyDown={(event) => handleRowKey(event, item.id)}>
              <td className="cfab-roadmap-node__id">{item.id}</td>
              <td>{item.title}</td>
              <td>{lanes.get(item.lane) ?? item.lane}</td>
              <td>{columnLabel(item.horizon)}</td>
              <td>
                <RoadmapStatusPill status={item.status} />
              </td>
              <td>{item.feature_size ?? item.size ?? ''}</td>
              <td onClick={(event) => event.stopPropagation()}>
                {item.feature !== null ? (
                  <EntityChip
                    target={{ entityType: 'feature', ref: { epic: epicSlug, feature: item.feature } }}
                    label={item.feature_name ?? item.feature}
                    status={item.feature_status ?? undefined}
                    onOpenEntity={onOpenEntity}
                  />
                ) : (
                  <span className="cfab-roadmap-muted">stub ({item.stub_status ?? 'unknown'})</span>
                )}
              </td>
              <td>
                <Dependencies item={item} />
              </td>
              <td>
                <span className="cfab-roadmap-table__markers">
                  <RunningAgentIndicator count={item.factory_run ? 1 : 0} icon={Factory} hideCount title="Factory run in progress" />
                  {item.open_asks.length > 0 && (
                    <span className="cfab-roadmap-card__asks" title={`${item.open_asks.length} waiting on you`}>
                      <Flag size={11} aria-hidden="true" />
                    </span>
                  )}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="cfab-roadmap-muted">No items match the filter.</p>}
    </div>
  )
}

export default RoadmapItemsTable
