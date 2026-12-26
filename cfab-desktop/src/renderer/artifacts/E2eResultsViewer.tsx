// e2e-results.json with its review reruns: failing cases first, every case's evidence, items and later reruns.
import { FileQuestion } from 'lucide-react'
import { asArray, asBoolean, asNumber, asObject, asString, asStringArray } from '../../shared/guards'
import type { RunArtifactScope } from '../../shared/runArtifacts'
import { EmptyState, MarkdownSkeleton, VerdictBadge } from '../components/shared'
import { useRunArtifact } from './useRunArtifact'
import { TolerantJsonView } from './TolerantJsonView'
import { acceptReruns, acceptResults } from './artifactShapes'
import { EvidenceChip } from './EvidenceChip'
import { RecommendationView } from './RecommendationView'
import { openEntity } from '../workbench/openEntity'
import './artifacts.css'

type Doc = Record<string, unknown>

interface RerunResult {
  rerun: number
  at: string | null
  track: string | null
  head: string | null
  result: Doc
}

function objects(value: unknown): Doc[] {
  return asArray(value)
    .map(asObject)
    .filter((item): item is Doc => item !== null)
}

function rerunsByCase(reruns: Doc | null): Map<string, RerunResult[]> {
  const byCase = new Map<string, RerunResult[]>()
  for (const rerun of objects(reruns?.reruns)) {
    const number = asNumber(rerun.rerun) ?? 0
    const track = asObject(rerun.track)
    for (const result of objects(rerun.cases)) {
      const id = asString(result.id)
      if (!id) continue
      byCase.set(id, [
        ...(byCase.get(id) ?? []),
        {
          rerun: number,
          at: asString(rerun.at),
          track: asString(track?.label) ?? asString(track?.id),
          head: asString(rerun.head),
          result
        }
      ])
    }
  }
  for (const list of byCase.values()) list.sort((a, b) => a.rerun - b.rerun)
  return byCase
}

function Evidence({ runId, scope, paths }: { runId: string; scope: RunArtifactScope; paths: readonly string[] }) {
  if (paths.length === 0) return null
  return (
    <div className="cfab-results-evidence">
      {paths.map((path) => (
        <EvidenceChip key={path} runId={runId} scope={scope} path={path} onOpenEntity={openEntity} />
      ))}
    </div>
  )
}

function ResultChip({ result, latest }: { result: string | null; latest?: boolean }) {
  return (
    <span className={`cfab-artifact-chip cfab-results-result cfab-results-result--${result ?? 'unknown'}`}>
      {result ?? 'no result'}
      {latest ? ' · latest' : ''}
    </span>
  )
}

function CaseCard({
  runId,
  scope,
  testCase,
  items,
  reruns
}: {
  runId: string
  scope: RunArtifactScope
  testCase: Doc
  items: readonly Doc[]
  reruns: readonly RerunResult[]
}) {
  const result = asString(testCase.result)
  const humanOnly = result === 'human-only'
  const requirements = asArray(testCase.requirements).map(String)
  const fixedInRound = asNumber(testCase.fixed_in_round)
  const deferred = asObject(testCase.deferred)
  const repair = asObject(testCase.test_repair)
  const repairCheck = asObject(repair?.check)
  const history = objects(testCase.history)
  const humanReason = asString(testCase.human_only)
  return (
    <li className="cfab-results-case">
      <div className="cfab-results-case__head">
        <code>{asString(testCase.id) ?? '—'}</code>
        <span className="cfab-results-case__title">{asString(testCase.title) ?? ''}</span>
        {asString(testCase.priority) && <span className="cfab-artifact-chip">{asString(testCase.priority)}</span>}
        {requirements.length > 0 && <span className="cfab-artifact-muted">{requirements.join(', ')}</span>}
      </div>
      <div className="cfab-results-case__line">
        {humanOnly ? (
          <span className="cfab-artifact-chip">human-only</span>
        ) : (
          <ResultChip result={result} latest={reruns.length === 0} />
        )}
        {asString(testCase.failure_class) && <span className="cfab-artifact-muted">{asString(testCase.failure_class)}</span>}
        {fixedInRound !== null && <span className="cfab-artifact-muted">fixed in round {fixedInRound}</span>}
      </div>
      {humanOnly && humanReason && <div className="cfab-results-case__line">Human-only: {humanReason}</div>}
      {asString(testCase.observed) && <p className="cfab-results-case__observed">{asString(testCase.observed)}</p>}
      {history.length > 0 && (
        <ul className="cfab-results-case__history">
          {history.map((entry, index) => (
            <li key={index}>
              pass {asNumber(entry.pass) ?? '—'}: {asString(entry.result) ?? '—'}
              {asString(entry.failure_class) && ` (${asString(entry.failure_class)})`}
              {asString(entry.observed) && ` — ${asString(entry.observed)}`}
            </li>
          ))}
        </ul>
      )}
      {deferred && (
        <div className="cfab-results-case__line">
          Deferred: {asString(deferred.reason) ?? '—'}
          {asString(deferred.human_action) && ` · human action: ${asString(deferred.human_action)}`}
        </div>
      )}
      {repair && (
        <div className="cfab-results-case__line">
          Test repair: {asString(repair.note) ?? '—'}
          {repairCheck && ` · ${asString(repairCheck.verdict) ?? '—'} by ${asString(repairCheck.by) ?? '—'}`}
          {asString(repairCheck?.why) && ` — ${asString(repairCheck?.why)}`}
        </div>
      )}
      <Evidence runId={runId} scope={scope} paths={asStringArray(testCase.evidence)} />
      {items.map((item, index) => (
        <div key={`${asString(item.id) ?? ''}-${index}`} className="cfab-results-item">
          <div>
            <code>{asString(item.id) ?? '—'}</code> {asString(item.kind) ?? ''}: {asString(item.title) ?? ''}
          </div>
          {asString(item.description) && <p className="cfab-results-case__observed">{asString(item.description)}</p>}
          <RecommendationView value={item.recommendation} />
        </div>
      ))}
      {reruns.length > 0 && (
        <ul className="cfab-results-reruns">
          {reruns.map((rerun, index) => (
            <li key={`${rerun.rerun}-${index}`}>
              <div className="cfab-results-case__line">
                Rerun {rerun.rerun}
                <ResultChip result={asString(rerun.result.result)} latest={index === reruns.length - 1} />
                {rerun.track && <span className="cfab-artifact-muted">{rerun.track}</span>}
                {rerun.head && <code>{rerun.head}</code>}
              </div>
              {asString(rerun.result.observed) && (
                <p className="cfab-results-case__observed">{asString(rerun.result.observed)}</p>
              )}
              <Evidence runId={runId} scope={scope} paths={asStringArray(rerun.result.evidence)} />
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

const OTHER_RESULTS = new Set(['flaky', 'deferred', 'human-only', 'obsolete', 'not-run'])

function ResultsBody({
  runId,
  scope,
  results,
  reruns
}: {
  runId: string
  scope: RunArtifactScope
  results: Doc
  reruns: Doc | null
}) {
  const cases = objects(results.cases)
  const items = new Map<string, Doc[]>()
  for (const item of objects(results.items)) {
    const id = asString(item.case) ?? ''
    items.set(id, [...(items.get(id) ?? []), item])
  }
  const rerunMap = rerunsByCase(reruns)
  const track = asObject(results.track)
  const lock = asObject(results.lock)
  const counts = asObject(results.counts)
  const status = asString(results.status)
  const violations = objects(lock?.violations)
  const intact = asBoolean(lock?.intact)

  const failing = cases.filter((c) => asString(c.result) === 'fail')
  const fixed = cases.filter((c) => asString(c.result) === 'pass' && asNumber(c.fixed_in_round) !== null)
  const passed = cases.filter((c) => asString(c.result) === 'pass' && asNumber(c.fixed_in_round) === null)
  const rest = cases.filter((c) => {
    const result = asString(c.result) ?? ''
    return result !== 'fail' && result !== 'pass'
  })

  const sections: Array<[string, Doc[]]> = [
    ['Failing', failing],
    ['Fixed', fixed],
    ['Passed', passed],
    ['Flaky, deferred, human-only, obsolete and not run', rest]
  ]

  return (
    <div className="cfab-results-viewer">
      <header className="cfab-findings-header">
        <div className="cfab-findings-header__badges">
          {status ? (
            <VerdictBadge kind="test" value={status} reason={asString(results.status_reason)} />
          ) : (
            <span className="cfab-artifact-muted">No verdict yet</span>
          )}
          {track && <span className="cfab-artifact-chip">{asString(track.label) ?? asString(track.id)}</span>}
          <span className="cfab-artifact-muted">
            Lock: {intact === null ? 'not locked' : intact ? 'intact' : 'violated'}
          </span>
        </div>
        {violations.length > 0 && (
          <div className="cfab-artifact-muted">
            Lock violations:{' '}
            {violations.map((v) => `${asString(v.case) ?? '—'} ${asString(v.change) ?? ''}`).join(', ')}
          </div>
        )}
        {counts && (
          <div className="cfab-artifact-muted">
            {Object.entries(counts)
              .map(([key, value]) => `${key.replace(/_/g, ' ')} ${asNumber(value) ?? '—'}`)
              .join(' · ')}
          </div>
        )}
        <div className="cfab-artifact-muted">
          {objects(results.passes).length} passes · {objects(results.rounds).length} fix rounds
          {reruns ? ` · ${objects(reruns.reruns).length} review reruns` : ''}
        </div>
      </header>
      {sections.map(([title, list]) =>
        list.length === 0 ? null : (
          <section key={title} className="cfab-findings-group">
            <h3 className="cfab-findings-group__title">
              {title} ({list.length})
            </h3>
            <ul className="cfab-findings-list">
              {list.map((testCase, index) => {
                const id = asString(testCase.id) ?? ''
                return (
                  <CaseCard
                    key={`${id}-${index}`}
                    runId={runId}
                    scope={scope}
                    testCase={testCase}
                    items={items.get(id) ?? []}
                    reruns={rerunMap.get(id) ?? []}
                  />
                )
              })}
            </ul>
          </section>
        )
      )}
      {rest.some((c) => !OTHER_RESULTS.has(asString(c.result) ?? '')) && (
        <p className="cfab-artifact-muted">Some cases carry a result this app does not know; it is shown raw.</p>
      )}
    </div>
  )
}

function RerunsOnly({ runId, scope, reruns }: { runId: string; scope: RunArtifactScope; reruns: Doc }) {
  const byCase = rerunsByCase(reruns)
  return (
    <div className="cfab-results-viewer">
      <p className="cfab-artifact-muted">No e2e-results.json beside these reruns.</p>
      <ul className="cfab-findings-list">
        {[...byCase.entries()].map(([id, list]) => (
          <CaseCard key={id} runId={runId} scope={scope} testCase={{ id }} items={[]} reruns={list} />
        ))}
      </ul>
    </div>
  )
}

function parseReruns(raw: string | undefined): Doc | null {
  if (!raw) return null
  try {
    return acceptReruns(JSON.parse(raw))
  } catch {
    return null
  }
}

export interface E2eResultsViewerProps {
  runId: string
  scope: RunArtifactScope
}

/** One view over e2e-results.json and the review-reruns.json in the same folder; either file opens it. */
export function E2eResultsViewer({ runId, scope }: E2eResultsViewerProps) {
  const results = useRunArtifact(runId, 'e2e-results.json', scope)
  const reruns = useRunArtifact(runId, 'review-reruns.json', scope)
  if ((results.isLoading && !results.data) || (reruns.isLoading && !reruns.data)) return <MarkdownSkeleton />

  const rerunsDoc = reruns.data?.exists ? parseReruns(reruns.data.content) : null
  if (!results.data?.exists) {
    if (reruns.data?.exists) {
      return (
        <TolerantJsonView
          raw={reruns.data.content}
          accept={acceptReruns}
          render={(doc) => <RerunsOnly runId={runId} scope={scope} reruns={doc} />}
        />
      )
    }
    return <EmptyState icon={FileQuestion} message="This run has no test results" />
  }
  return (
    <TolerantJsonView
      raw={results.data.content}
      accept={acceptResults}
      render={(doc) => <ResultsBody runId={runId} scope={scope} results={doc} reruns={rerunsDoc} />}
    />
  )
}

export default E2eResultsViewer
