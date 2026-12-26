// findings.json: every item grouped by route, decisions by type, with the checker's record and outcome.
import { asArray, asNumber, asObject, asString, asStringArray } from '../../shared/guards'
import { VerdictBadge } from '../components/shared'
import { RecommendationView } from './RecommendationView'
import './artifacts.css'

type Doc = Record<string, unknown>

const ROUTE_ORDER = ['triage', 'minor', 'backlog', 'decision', 'audit'] as const
const ROUTE_LABELS: Record<string, string> = {
  triage: 'Triage',
  minor: 'Minor',
  backlog: 'Backlog',
  decision: 'Decisions',
  audit: 'Audit'
}
const DECISION_TYPES = ['rd-conflict', 'scope', 'contract', 'unresolved', 'backlog'] as const
const KNOWN_MARKS = new Set(['pre-existing', 'matches-rd', 'accepted-automatically', 'rd-amendment', 'unchecked'])
const KNOWN_OUTCOMES = new Set([
  'fixed-by-triage',
  'accepted',
  'declined',
  'deferred',
  'filed',
  'dismissed',
  'auto-decided',
  'fixed-in-testing'
])

function objects(value: unknown): Doc[] {
  return asArray(value)
    .map(asObject)
    .filter((item): item is Doc => item !== null)
}

function AgentTallies({ title, agents }: { title: string; agents: unknown }) {
  const rows = objects(agents)
  if (rows.length === 0) return null
  return (
    <div className="cfab-findings-tally">
      <div className="cfab-artifact-muted">{title}</div>
      <table className="cfab-artifact-table">
        <thead>
          <tr>
            <th>Agent</th>
            <th>Reported</th>
            <th>Merged</th>
            <th>Real</th>
            <th>Rejected</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((agent, index) => (
            <tr key={index}>
              <td>{asString(agent.agent) ?? '—'}</td>
              <td>{asNumber(agent.reported) ?? '—'}</td>
              <td>{asNumber(agent.merged) ?? '—'}</td>
              <td>{asNumber(agent.real) ?? '—'}</td>
              <td>{asNumber(agent.rejected) ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function FixStatus({ label, value }: { label: string; value: unknown }) {
  const fix = asObject(value)
  if (!fix) return null
  const commits = asStringArray(fix.commits)
  const round = asNumber(fix.round)
  return (
    <div className="cfab-findings-item__line">
      <span className="cfab-artifact-muted">{label}:</span> {asString(fix.status) ?? '—'}
      {round !== null && ` (round ${round})`}
      {commits.length > 0 && <code> {commits.join(', ')}</code>}
      {asString(fix.note) && <span> — {asString(fix.note)}</span>}
    </div>
  )
}

function CheckRecord({ value }: { value: unknown }) {
  const check = asObject(value)
  if (!check) return null
  const evidence = objects(check.evidence)
  return (
    <div className="cfab-findings-item__line">
      <span className="cfab-artifact-muted">Checker:</span> {asString(check.verdict) ?? '—'} · origin{' '}
      {asString(check.origin) ?? '—'} · impact {asString(check.impact) ?? '—'} · confidence{' '}
      {asString(check.confidence) ?? '—'}
      {asString(check.checker) && <span className="cfab-artifact-muted"> ({asString(check.checker)})</span>}
      {evidence.length > 0 && (
        <ul className="cfab-findings-item__evidence">
          {evidence.map((entry, index) => (
            <li key={index}>
              {asString(entry.ref) ? <code>{asString(entry.ref)}</code> : <code>{asString(entry.probe) ?? ''}</code>}{' '}
              {asString(entry.note) ?? asString(entry.output) ?? ''}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function FindingItem({ item, showRoute }: { item: Doc; showRoute?: boolean }) {
  const location = asObject(item.location)
  const path = asString(location?.path)
  const line = asNumber(location?.line)
  const round = asNumber(item.round)
  const stage = asString(item.stage)
  const marks = asStringArray(item.marks)
  const foundBy = asStringArray(item.found_by)
  const outcome = asObject(item.outcome)
  const outcomeValue = asString(outcome?.value)
  return (
    <li className="cfab-findings-item">
      <div className="cfab-findings-item__head">
        <code>{asString(item.id) ?? '—'}</code>
        <span className="cfab-artifact-muted">{asString(item.key) ?? ''}</span>
        {showRoute && <span className="cfab-artifact-chip cfab-artifact-chip--unknown">route {asString(item.route) ?? 'missing'}</span>}
        {stage && <span className="cfab-artifact-chip">{stage === 'testing' && round !== null ? `testing round ${round}` : stage}</span>}
        {marks.map((mark) => (
          <span key={mark} className={KNOWN_MARKS.has(mark) ? 'cfab-artifact-chip' : 'cfab-artifact-chip cfab-artifact-chip--unknown'}>
            {mark}
          </span>
        ))}
        {outcomeValue && (
          <span className={KNOWN_OUTCOMES.has(outcomeValue) ? 'cfab-artifact-chip cfab-artifact-chip--outcome' : 'cfab-artifact-chip cfab-artifact-chip--unknown'}>
            {outcomeValue}
          </span>
        )}
      </div>
      <div className="cfab-findings-item__title">{asString(item.title) ?? 'Untitled item'}</div>
      {path && (
        <code className="cfab-findings-item__location">
          {path}
          {line !== null ? `:${line}` : ''}
        </code>
      )}
      {asString(item.description) && <p className="cfab-findings-item__description">{asString(item.description)}</p>}
      {foundBy.length > 0 && (
        <div className="cfab-findings-item__line">
          <span className="cfab-artifact-muted">Found by:</span> {foundBy.join(', ')}
        </div>
      )}
      <CheckRecord value={item.check} />
      {asString(item.decision_type) !== null && <RecommendationView value={item.recommendation} />}
      <FixStatus label="Triage" value={item.triage} />
      <FixStatus label="Testing" value={item.testing} />
      {outcome && (
        <div className="cfab-findings-item__line">
          <span className="cfab-artifact-muted">Outcome:</span> {outcomeValue ?? '—'}
          {asString(outcome.by) && ` by ${asString(outcome.by)}`}
          {asString(outcome.note) && ` — ${asString(outcome.note)}`}
        </div>
      )}
    </li>
  )
}

function ItemList({ items, showRoute }: { items: readonly Doc[]; showRoute?: boolean }) {
  return (
    <ul className="cfab-findings-list">
      {items.map((item, index) => (
        <FindingItem key={`${asString(item.id) ?? ''}-${index}`} item={item} showRoute={showRoute} />
      ))}
    </ul>
  )
}

function DecisionGroups({ items }: { items: readonly Doc[] }) {
  const types = [
    ...DECISION_TYPES,
    ...new Set(
      items.map((item) => asString(item.decision_type) ?? 'none').filter((type) => !(DECISION_TYPES as readonly string[]).includes(type))
    )
  ]
  return (
    <>
      {types.map((type) => {
        const group = items.filter((item) => (asString(item.decision_type) ?? 'none') === type)
        if (group.length === 0) return null
        return (
          <div key={type} className="cfab-findings-subgroup">
            <h4 className="cfab-findings-subgroup__title">
              {type} ({group.length})
            </h4>
            <ItemList items={group} />
          </div>
        )
      })}
    </>
  )
}

export function FindingsViewer({ document: doc }: { document: Doc }) {
  const items = objects(doc.items)
  const qc = asObject(doc.qc)
  const triage = asObject(doc.triage)
  const testing = asObject(doc.testing)
  const qcStatus = asString(qc?.qc_status)
  const triageStatus = asString(triage?.triage_status)
  const known = new Set<string>(ROUTE_ORDER)
  const other = items.filter((item) => !known.has(asString(item.route) ?? ''))

  return (
    <div className="cfab-findings-viewer">
      <header className="cfab-findings-header">
        <div className="cfab-findings-header__badges">
          {qcStatus && <VerdictBadge kind="qc" value={qcStatus} />}
          {triageStatus && <VerdictBadge kind="triage" value={triageStatus} />}
          <span className="cfab-artifact-muted">{items.length} items</span>
        </div>
        <AgentTallies title="QC agents" agents={qc?.agents} />
        <AgentTallies title="Triage self-check" agents={asObject(triage?.self_check)?.agents} />
        {objects(testing?.self_checks).map((check, index) => (
          <AgentTallies key={index} title={`Testing self-check, round ${asNumber(check.round) ?? '—'}`} agents={check.agents} />
        ))}
      </header>
      {ROUTE_ORDER.map((route) => {
        const group = items.filter((item) => asString(item.route) === route)
        if (group.length === 0) return null
        return (
          <section key={route} className="cfab-findings-group">
            <h3 className="cfab-findings-group__title">
              {ROUTE_LABELS[route]} ({group.length})
            </h3>
            {route === 'decision' ? <DecisionGroups items={group} /> : <ItemList items={group} />}
          </section>
        )
      })}
      {other.length > 0 && (
        <section className="cfab-findings-group">
          <h3 className="cfab-findings-group__title">Other ({other.length})</h3>
          <ItemList items={other} showRoute />
        </section>
      )}
    </div>
  )
}

export default FindingsViewer
