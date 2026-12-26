// A run's artifacts: the file-to-kind table, labels, chip order, store paths and which viewer opens each.
import { REPORT_FILENAME_TO_TYPE } from './storePaths'
import type { FactoryRunRef, ReportType } from './types/planning'

// Bookkeeping's kind table, for mirror listings only; a run dir's own map carries its kinds.
export const ARTIFACT_KINDS: Readonly<Record<string, string>> = {
  'run-state.json': 'run_state',
  'project.json': 'project',
  'progress.md': 'progress',
  'test-contract.md': 'test_contract',
  'qc-report.md': 'qc_report',
  'findings.json': 'findings',
  'triage-report.md': 'triage_report',
  'triage-state.md': 'triage_state',
  'e2e.md': 'manual_tests',
  'DIFF.md': 'diff_markdown',
  'diff.html': 'diff_html',
  'run-metrics.json': 'run_metrics',
  'e2e-results.json': 'e2e_results',
  'test-report.md': 'test_report',
  'review-checklist.md': 'review_checklist',
  'review-reruns.json': 'review_reruns',
  'backlog-handoff.md': 'backlog_handoff',
  'evidence/': 'evidence_dir',
  'evidence/index.json': 'evidence_index'
}

export const OTHER_KIND = 'other'
export const EVIDENCE_DIR = 'evidence/'
export const EVIDENCE_INDEX = 'evidence/index.json'

/** Kind to label, in chip order: these kinds get a chip, every other entry goes under "More". */
export const ARTIFACT_LABELS: Readonly<Record<string, string>> = {
  qc_report: 'QC Report',
  findings: 'Findings',
  triage_report: 'Triage Report',
  manual_tests: 'Manual Test Plan',
  test_report: 'Test Report',
  e2e_results: 'Test Results',
  review_reruns: 'Review Reruns',
  evidence_dir: 'Evidence',
  review_checklist: 'Review Checklist',
  backlog_handoff: 'Backlog Hand-off',
  diff_markdown: 'Diff',
  test_contract: 'Test Contract',
  run_metrics: 'Run Metrics'
}

const CHIP_ORDER: readonly string[] = Object.keys(ARTIFACT_LABELS)

export interface RunArtifact {
  name: string
  kind: string
  /** cfab-dir-relative, the argument `store.readArtifact` takes. */
  storePath: string
}

export type RunArtifactScope = { kind: 'run' } | { kind: 'mirror'; epic: string; feature: string }

export type ArtifactViewer = 'markdown' | 'diff' | 'findings' | 'e2e-results' | 'evidence' | 'json' | 'text'

/** A file inside the evidence folder belongs to the folder's kind; the index has its own. */
export function kindOf(name: string): string {
  if (Object.hasOwn(ARTIFACT_KINDS, name)) return ARTIFACT_KINDS[name]
  if (name.startsWith(EVIDENCE_DIR)) return 'evidence_dir'
  return OTHER_KIND
}

export function runArtifactPath(runId: string, name: string): string {
  return `factory/runs/${runId}/${name}`
}

export function mirrorArtifactPath(epic: string, feature: string, runId: string, name: string): string {
  return `planning/epics/${epic}/features/${feature}/factory-runs/${runId}/${name}`
}

export function artifactStorePath(scope: RunArtifactScope, runId: string, name: string): string {
  return scope.kind === 'run' ? runArtifactPath(runId, name) : mirrorArtifactPath(scope.epic, scope.feature, runId, name)
}

export function artifactLabel(kind: string, name: string): string {
  return Object.hasOwn(ARTIFACT_LABELS, kind) ? ARTIFACT_LABELS[kind] : name
}

export function viewerFor(kind: string, name: string): ArtifactViewer {
  switch (kind) {
    case 'qc_report':
    case 'triage_report':
    case 'test_report':
    case 'manual_tests':
    case 'test_contract':
    case 'progress':
    case 'triage_state':
    case 'review_checklist':
    case 'backlog_handoff':
      return 'markdown'
    case 'diff_markdown':
      return 'diff'
    case 'findings':
      return 'findings'
    case 'e2e_results':
    case 'review_reruns':
      return 'e2e-results'
    case 'evidence_dir':
    case 'evidence_index':
      return 'evidence'
    case 'run_metrics':
    case 'run_state':
    case 'project':
      return 'json'
    default:
      if (kind.endsWith('_report')) return 'markdown'
      if (name.endsWith('.md')) return 'markdown'
      if (name.endsWith('.json')) return 'json'
      return 'text'
  }
}

export function makeRunArtifact(scope: RunArtifactScope, runId: string, name: string, kind = kindOf(name)): RunArtifact {
  return { name, kind, storePath: artifactStorePath(scope, runId, name) }
}

/** A run dir's artifacts: its map when it has one, else the four fixed files older runs were checked for. */
export function runArtifactsOf(
  runId: string,
  artifacts: Readonly<Record<string, { path: string; kind: string }>> | null,
  flags: { hasQcReport?: boolean; hasTriageReport?: boolean; hasE2e?: boolean; hasDiff?: boolean }
): RunArtifact[] {
  const scope: RunArtifactScope = { kind: 'run' }
  if (artifacts) {
    return Object.entries(artifacts).map(([name, entry]) => makeRunArtifact(scope, runId, entry.path || name, entry.kind))
  }
  const fixed: Array<[boolean | undefined, string]> = [
    [flags.hasQcReport, 'qc-report.md'],
    [flags.hasTriageReport, 'triage-report.md'],
    [flags.hasE2e, 'e2e.md'],
    [flags.hasDiff, 'DIFF.md']
  ]
  return fixed.filter(([present]) => present).map(([, name]) => makeRunArtifact(scope, runId, name))
}

const RECORDED_PATH_FIELDS = [
  'qc_report_path',
  'triage_report_path',
  'manual_test_suite_path',
  'diff_path',
  'findings_path',
  'e2e_results_path',
  'test_report_path',
  'evidence_index_path'
] as const

/** A recorded run's mirror artifacts: recorded `*_path` files under this run's folder, then the rest of the listing. */
export function mirrorArtifactsOf(
  epic: string,
  feature: string,
  entry: FactoryRunRef,
  listing: ReadonlyArray<{ name: string; kind: string }>
): RunArtifact[] {
  const scope: RunArtifactScope = { kind: 'mirror', epic, feature }
  const prefix = `factory-runs/${entry.run_id}/`
  const names: string[] = []
  for (const field of RECORDED_PATH_FIELDS) {
    const recorded = entry[field]
    if (typeof recorded !== 'string' || !recorded.startsWith(prefix)) continue
    const name = recorded.slice(prefix.length)
    if (name && !name.split('/').includes('..') && !names.includes(name)) names.push(name)
  }
  const listed = new Map(listing.map((item) => [item.name, item.kind]))
  for (const item of listing) {
    if (!names.includes(item.name)) names.push(item.name)
  }
  return names.map((name) => makeRunArtifact(scope, entry.run_id, name, listed.get(name) ?? kindOf(name)))
}

/** Splits artifacts into chips (in chip order, one per kind) and the rest, which go under "More (n)". */
export function orderArtifacts(artifacts: readonly RunArtifact[]): { chips: RunArtifact[]; more: RunArtifact[] } {
  const chips: RunArtifact[] = []
  const more: RunArtifact[] = []
  const seenKinds = new Set<string>()
  for (const artifact of artifacts) {
    if (CHIP_ORDER.includes(artifact.kind) && !seenKinds.has(artifact.kind)) {
      seenKinds.add(artifact.kind)
      chips.push(artifact)
    } else {
      more.push(artifact)
    }
  }
  chips.sort((a, b) => CHIP_ORDER.indexOf(a.kind) - CHIP_ORDER.indexOf(b.kind))
  return { chips, more }
}

const LEGACY_REPORT_FILENAMES: Readonly<Record<ReportType, string>> = Object.fromEntries(
  Object.entries(REPORT_FILENAME_TO_TYPE).map(([filename, type]) => [type, filename])
) as Record<ReportType, string>

/** The file a legacy `report` or `factory-report` ref names, so restored layouts open as run artifacts. */
export function legacyReportFilename(reportType: ReportType): string {
  return LEGACY_REPORT_FILENAMES[reportType]
}

/** The report type a legacy `factory-report` ref named a run file by, which its panel's id and title still use. */
export function legacyReportType(name: string): string {
  return Object.hasOwn(REPORT_FILENAME_TO_TYPE, name) ? REPORT_FILENAME_TO_TYPE[name] : name
}
