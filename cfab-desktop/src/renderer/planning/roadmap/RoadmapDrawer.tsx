import type { ReactNode } from 'react'
import { AlertTriangle, Factory, Flag, MessageSquare, Plus, X } from 'lucide-react'
import type { EntityRef } from '../../../shared/entity'
import type { RoadmapItem, RoadmapView } from '../../../shared/types/roadmap'
import { columnLabel } from '../../../shared/roadmap/roadmapStatus'
import { dependentsOf } from '../../../shared/roadmap/roadmapTrace'
import { EntityChip, MarkdownViewer } from '../../components/shared'
import { useFactoryRun } from '../../factory/useFactory'
import { RunningAgentIndicator } from '../RunningAgentIndicator'
import { RoadmapStatusPill } from './RoadmapStatusPill'
import { useRoadmapLaunch } from './useRoadmapLaunch'
import './roadmap.css'

export interface RoadmapDrawerProps {
  epicSlug: string
  slug: string
  view: RoadmapView
  item: RoadmapItem
  onClose: () => void
  onNavigate: (id: string) => void
  onOpenEntity: (ref: EntityRef) => void
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="cfab-roadmap-drawer__section">
      <h3>{title}</h3>
      {children}
    </section>
  )
}

function ItemButton({ item, blocking, soft, onNavigate }: { item: RoadmapItem | undefined; blocking?: boolean; soft?: boolean; onNavigate: (id: string) => void }) {
  if (!item) return null
  return (
    <li>
      <button type="button" className="cfab-roadmap-drawer__link" onClick={() => onNavigate(item.id)}>
        <span className="cfab-roadmap-node__id">{item.id}</span> {item.title}
      </button>
      <RoadmapStatusPill status={item.status} />
      {soft && <span className="cfab-roadmap-muted">soft</span>}
      {blocking && <span className="cfab-roadmap-drawer__blocking">blocking</span>}
    </li>
  )
}

function LiveRunLine({ item, onOpenEntity }: { item: RoadmapItem; onOpenEntity: (ref: EntityRef) => void }) {
  const runId = item.factory_run?.run_id ?? ''
  const { data: run } = useFactoryRun(runId)
  if (!item.factory_run || !runId) return null
  const phase = run?.phase || item.factory_run.phase || 'running'
  return (
    <div className="cfab-roadmap-drawer__run">
      <RunningAgentIndicator count={1} icon={Factory} hideCount title="Factory run in progress" />
      <span>
        Factory run {runId} · {phase}
      </span>
      <button type="button" className="cfab-roadmap-link" onClick={() => onOpenEntity({ entityType: 'run', ref: { run: runId } })}>
        Open run monitor
      </button>
    </div>
  )
}

export function RoadmapDrawer({ epicSlug, slug, view, item, onClose, onNavigate, onOpenEntity }: RoadmapDrawerProps) {
  const launch = useRoadmapLaunch()
  const byId = new Map(view.items.map((entry) => [entry.id, entry]))
  const lane = view.lanes.find((entry) => entry.id === item.lane)
  const issues = view.issues.filter((issue) => issue.item === item.id)
  const missingFeature = issues.some((issue) => issue.reason === 'missing_feature')
  const asks = view.asks.filter((ask) => ask.status === 'open' && ask.items.some((ref) => ref.toLowerCase() === item.id.toLowerCase()))
  const dependents = dependentsOf(view.items, item.id)
  const latest = item.latest_run

  return (
    <aside className="cfab-roadmap-drawer" aria-label={`${item.id}: ${item.title}`}>
      <header className="cfab-roadmap-drawer__header">
        <span className="cfab-roadmap-node__id">{item.id}</span>
        <h2>{item.title}</h2>
        <button type="button" className="cfab-roadmap-drawer__close" aria-label="Close" onClick={onClose}>
          <X size={14} aria-hidden="true" />
        </button>
      </header>

      <div className="cfab-roadmap-drawer__facts">
        <RoadmapStatusPill status={item.status} />
        <span>{lane?.name ?? item.lane}</span>
        <span>{columnLabel(item.column)}</span>
        <span className="cfab-roadmap-muted">horizon {columnLabel(item.horizon)}</span>
        {(item.feature_size ?? item.size) && <span>{item.feature_size ?? item.size}</span>}
        {item.note && <span className="cfab-roadmap-muted">{item.note}</span>}
      </div>

      {item.brief && (
        <Section title="Brief">
          <MarkdownViewer content={item.brief} />
        </Section>
      )}

      {item.feature !== null ? (
        <Section title="Feature">
          {missingFeature || item.feature_status === null ? (
            <span className="cfab-roadmap-drawer__missing">
              <AlertTriangle size={12} className="cfab-roadmap-warning" aria-hidden="true" /> {item.feature} (missing)
            </span>
          ) : (
            <EntityChip
              target={{ entityType: 'feature', ref: { epic: epicSlug, feature: item.feature } }}
              label={`${item.feature_name ?? item.feature} · ${item.feature_status}`}
              status={item.feature_status}
              onOpenEntity={onOpenEntity}
            />
          )}
          {latest && (
            <div className="cfab-roadmap-drawer__latest">
              Latest run {latest.run_id ?? '—'} · {latest.status ?? '—'} · QC {latest.qc_status ?? '—'} · triage {latest.triage_status ?? '—'} · test{' '}
              {latest.test_status ?? '—'}
              {latest.sign_off?.outcome && ` · signed off ${latest.sign_off.outcome}`}
            </div>
          )}
          <LiveRunLine item={item} onOpenEntity={onOpenEntity} />
        </Section>
      ) : (
        <Section title="Stub">
          <div className="cfab-roadmap-drawer__stub">
            <span>Stub ({item.stub_status ?? 'unknown'})</span>
            {item.stub_status === 'done' ? (
              <span className="cfab-roadmap-muted">Landed outside the pipeline: {item.note ?? ''}</span>
            ) : (
              <button
                type="button"
                className="cfab-roadmap-card__button"
                onClick={() => launch({ kind: 'create', epic: epicSlug, slug, item: item.id })}
              >
                <Plus size={12} aria-hidden="true" /> Create feature
              </button>
            )}
          </div>
        </Section>
      )}

      {(item.depends_on.length > 0 || item.soft_depends_on.length > 0) && (
        <Section title="Depends on">
          <ul className="cfab-roadmap-drawer__list">
            {item.depends_on.map((id) => (
              <ItemButton key={`hard:${id}`} item={byId.get(id)} blocking={item.blocked_by.includes(id)} onNavigate={onNavigate} />
            ))}
            {item.soft_depends_on.map((id) => (
              <ItemButton key={`soft:${id}`} item={byId.get(id)} soft onNavigate={onNavigate} />
            ))}
          </ul>
        </Section>
      )}

      {dependents.length > 0 && (
        <Section title="Needed by">
          <ul className="cfab-roadmap-drawer__list">
            {dependents.map((dependent) => (
              <ItemButton key={dependent.id} item={dependent} onNavigate={onNavigate} />
            ))}
          </ul>
        </Section>
      )}

      {asks.length > 0 && (
        <Section title="Waiting on you">
          <ul className="cfab-roadmap-drawer__list">
            {asks.map((ask) => (
              <li key={ask.id} className="cfab-roadmap-drawer__ask">
                <span>
                  <Flag size={11} aria-hidden="true" /> <strong>{ask.id}</strong> {ask.title}
                </span>
                {ask.recommendation && <span className="cfab-roadmap-muted">Recommended: {ask.recommendation}</span>}
                <button
                  type="button"
                  className="cfab-roadmap-card__button"
                  onClick={() => launch({ kind: 'discuss', epic: epicSlug, slug, ask: ask.id })}
                >
                  <MessageSquare size={12} aria-hidden="true" /> Discuss
                </button>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {issues.length > 0 && (
        <Section title="Issues">
          <ul className="cfab-roadmap-drawer__list">
            {issues.map((issue, index) => (
              <li key={`${issue.reason}:${index}`}>
                <AlertTriangle size={11} className="cfab-roadmap-warning" aria-hidden="true" />{' '}
                {issue.reason === 'missing_feature' ? 'Its linked feature no longer exists' : issue.reason}
              </li>
            ))}
          </ul>
        </Section>
      )}
    </aside>
  )
}

export default RoadmapDrawer
