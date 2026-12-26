import { relative } from 'node:path'
import type {
  DocumentContent,
  Epic,
  EpicListResponse,
  EpicSelectionData,
  EpicSummary,
  EpicsFilter,
  Feature,
  FeatureSummary,
  FactoryRunRef,
  GrailDocument,
  PlanSummary,
  Quest,
  QuestRef,
  QuestSummary,
  RDSummary,
  ReportType,
  ShardDocument,
  ShardSummary,
  SignOff,
  SignOffWaiver,
  SizeDetails
} from '@shared/types/planning'
import { asArray, asObject, asString } from '../../../shared/guards'
import { readArtifact } from '../readArtifact'
import { readJsonFile, readMarkdownFile } from '../storeIo'
import {
  epicDescriptionPath,
  epicJsonPath,
  epicsJsonPath,
  featureFrdPath,
  featureJsonPath,
  planningDir,
  planPath,
  questGoalPath,
  questGrailPath,
  questJsonPath,
  questShardPath,
  rdPath,
  reportPath
} from '../pathResolver'

// ---------------------------------------------------------------------
// Raw on-disk shapes (planning_service.py / schemas.md field-by-field
// reference). Permissive/partial -- every read below applies the same
// default-on-missing discipline the port readers use (`qr.get("provides",
// "")`), never assuming a field is present.
// ---------------------------------------------------------------------

interface RawEpicRegistryEntry {
  slug: string
  name: string
  status?: string
  created_at?: string
  updated_at?: string
}

interface RawEpicsJson {
  epics?: RawEpicRegistryEntry[]
}

interface RawQuestSummary {
  slug: string
  name: string
  status?: string
  created_by_feature?: string
}

interface RawFeatureSummary {
  slug: string
  name: string
  status?: string
  type?: string
  quest_progress?: string
  rd_progress?: string
  plan_progress?: string
}

interface RawEpicDetail {
  slug: string
  name: string
  status?: string
  description?: string
  related_projects?: string[]
  quests?: RawQuestSummary[]
  features?: RawFeatureSummary[]
  created_at?: string
  updated_at?: string
}

interface RawShardMapEntry {
  slug: string
  question: string
  status?: string
  priority?: number
  depends_on?: string[]
  completed_at?: string
}

interface RawQuestDetail {
  slug: string
  name: string
  status?: string
  goal_summary?: string
  shard_map?: RawShardMapEntry[]
  referenced_by_features?: string[]
  related_projects?: string[]
  related_systems?: string[]
  created_at?: string
  updated_at?: string
}

interface RawQuestRef {
  slug: string
  status?: string
  provides?: string
  grail_path?: string
}

interface RawRDEntry {
  slug: string
  name: string
  scope?: string
  layer?: string
  status?: string
  path?: string
}

interface RawPlanEntry {
  slug: string
  name: string
  rd_slug?: string
  status?: string
  path?: string
  // The live schema calls this field `requirements` (schemas.md, the
  // `create-plan` cfab verb); the older port-source reference reads
  // `stories`. Accept either, `requirements` first, so this loader tracks
  // the current on-disk contract without silently dropping legacy data.
  requirements?: number
  stories?: number
  executed?: boolean
}

interface RawFactoryRunEntry {
  run_id: string
  plan_slug?: string
  started_at?: string
  completed_at?: string
  status?: string
  qc_status?: string
  triage_status?: string
  qc_report_path?: string
  triage_report_path?: string
  manual_test_suite_path?: string
  manual_test_count?: number
  diff_path?: string
  source?: unknown
  pipeline_version?: unknown
  deploy_commit?: unknown
  test_status?: unknown
  test_status_reason?: unknown
  test_track?: unknown
  findings_path?: unknown
  e2e_results_path?: unknown
  test_report_path?: unknown
  evidence_index_path?: unknown
  sign_off?: unknown
  sign_off_history?: unknown
}

interface RawFeatureDetail {
  slug: string
  name: string
  status?: string
  type?: string
  size?: string
  size_details?: SizeDetails
  quest_refs?: RawQuestRef[]
  related_projects?: string[]
  related_systems?: string[]
  related_integrations?: string[]
  rds?: RawRDEntry[]
  plans?: RawPlanEntry[]
  factory_runs?: unknown
  depends_on?: unknown
  created_at?: string
  updated_at?: string
}

function mapSignOff(raw: unknown): SignOff | null {
  const signOff = asObject(raw)
  if (!signOff) return null
  const waivers: SignOffWaiver[] = []
  for (const item of asArray(signOff.waivers)) {
    const waiver = asObject(item)
    const caseId = asString(waiver?.case)
    if (waiver && caseId !== null) waivers.push({ case: caseId, note: asString(waiver.note) ?? '' })
  }
  return {
    outcome: asString(signOff.outcome) ?? '',
    signed_at: asString(signOff.signed_at),
    waivers,
    run_waiver: asString(signOff.run_waiver),
    note: asString(signOff.note),
    by: asString(signOff.by)
  }
}

function isFactoryRunEntry(value: unknown): value is RawFactoryRunEntry {
  return asObject(value) !== null && typeof (value as { run_id?: unknown }).run_id === 'string'
}

// The newer fields are added only when present, so an older entry keeps exactly the keys it always had.
export function mapFactoryRunEntry(fr: RawFactoryRunEntry): FactoryRunRef {
  const ref: FactoryRunRef = {
    run_id: fr.run_id,
    plan_slug: fr.plan_slug ?? '',
    started_at: fr.started_at,
    completed_at: fr.completed_at,
    status: fr.status ?? '',
    qc_status: fr.qc_status,
    triage_status: fr.triage_status,
    qc_report_path: fr.qc_report_path ?? '',
    triage_report_path: fr.triage_report_path ?? '',
    manual_test_suite_path: fr.manual_test_suite_path ?? '',
    manual_test_count: fr.manual_test_count ?? 0,
    diff_path: fr.diff_path
  }
  const strings = [
    'source',
    'pipeline_version',
    'deploy_commit',
    'test_status',
    'findings_path',
    'e2e_results_path',
    'test_report_path',
    'evidence_index_path'
  ] as const
  for (const key of strings) {
    const value = asString(fr[key])
    if (value !== null) ref[key] = value
  }
  if ('test_status_reason' in fr) ref.test_status_reason = asString(fr.test_status_reason)
  const track = asObject(fr.test_track)
  const trackId = asString(track?.id)
  if (track && trackId !== null) ref.test_track = { id: trackId, label: asString(track.label) ?? trackId }
  if ('sign_off' in fr) ref.sign_off = mapSignOff(fr.sign_off)
  if (Array.isArray(fr.sign_off_history)) {
    ref.sign_off_history = fr.sign_off_history.map(mapSignOff)
  }
  return ref
}

/** Maps a raw `factory_runs[]` value, skipping any element that is not an object with a string `run_id`. */
export function mapFactoryRuns(raw: unknown): FactoryRunRef[] {
  return asArray(raw).filter(isFactoryRunEntry).map(mapFactoryRunEntry)
}

function toRelative(planningRoot: string, absolutePath: string): string {
  return relative(planningRoot, absolutePath)
}

// ---------------------------------------------------------------------
// Epics
// ---------------------------------------------------------------------

export async function getEpics(cfabDir: string, filter?: EpicsFilter): Promise<EpicListResponse> {
  const registry = await readJsonFile<RawEpicsJson>(epicsJsonPath(cfabDir))
  if (!registry) return { epics: [] }

  const epics: EpicSummary[] = []
  for (const entry of registry.epics ?? []) {
    const detail = await readJsonFile<RawEpicDetail>(epicJsonPath(cfabDir, entry.slug))

    let questCount = 0
    let questComplete = 0
    let featureCount = 0
    let featureComplete = 0
    let featureExecuted = 0
    let featureDevFrd = 0
    let featureDevFrdExecuted = 0
    let relatedProjects: string[] = []

    if (detail) {
      const quests = detail.quests ?? []
      questCount = quests.length
      questComplete = quests.filter((q) => q.status === 'complete').length

      const features = detail.features ?? []
      featureDevFrd = features.filter((f) => f.type === 'dev_frd').length
      featureDevFrdExecuted = features.filter(
        (f) => f.type === 'dev_frd' && f.status === 'executed'
      ).length
      featureCount = features.filter((f) => f.type !== 'dev_frd').length
      featureComplete = features.filter(
        (f) => f.type !== 'dev_frd' && (f.status === 'complete' || f.status === 'executed')
      ).length
      featureExecuted = features.filter(
        (f) => f.type !== 'dev_frd' && f.status === 'executed'
      ).length
      relatedProjects = detail.related_projects ?? []
    }

    const summary: EpicSummary = {
      slug: entry.slug,
      name: entry.name,
      status: (entry.status ?? 'active') as EpicSummary['status'],
      quest_count: questCount,
      quest_complete: questComplete,
      feature_count: featureCount,
      feature_complete: featureComplete,
      feature_executed: featureExecuted,
      feature_dev_frd: featureDevFrd,
      feature_dev_frd_executed: featureDevFrdExecuted,
      related_projects: relatedProjects,
      created_at: entry.created_at,
      updated_at: entry.updated_at
    }

    if (!filter?.status || summary.status === filter.status) {
      epics.push(summary)
    }
  }

  return { epics }
}

export async function getEpic(cfabDir: string, epicSlug: string): Promise<Epic | null> {
  const detail = await readJsonFile<RawEpicDetail>(epicJsonPath(cfabDir, epicSlug))
  if (!detail) return null

  const description = await readMarkdownFile(epicDescriptionPath(cfabDir, epicSlug))

  const quests: QuestSummary[] = (detail.quests ?? []).map((q) => ({
    slug: q.slug,
    name: q.name,
    status: (q.status ?? 'pending') as QuestSummary['status'],
    created_by_feature: q.created_by_feature
  }))

  const features: FeatureSummary[] = (detail.features ?? []).map((f) => ({
    slug: f.slug,
    name: f.name,
    status: (f.status ?? 'created') as FeatureSummary['status'],
    type: f.type as FeatureSummary['type'],
    quest_progress: f.quest_progress,
    rd_progress: f.rd_progress,
    plan_progress: f.plan_progress
  }))

  return {
    slug: detail.slug,
    name: detail.name,
    status: detail.status ?? 'active',
    description,
    related_projects: detail.related_projects ?? [],
    quests,
    features,
    created_at: detail.created_at,
    updated_at: detail.updated_at
  }
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string') ? (value as string[]) : []
}

/** The epic's features (in epic.json order, each read from its feature.json) and quests, for the export dialog. */
export async function getEpicExportData(cfabDir: string, epicSlug: string): Promise<EpicSelectionData | null> {
  const detail = await readJsonFile<RawEpicDetail>(epicJsonPath(cfabDir, epicSlug))
  if (!detail) return null

  const features: EpicSelectionData['features'] = []
  for (const entry of asArray(detail.features) as RawFeatureSummary[]) {
    if (typeof asObject(entry)?.slug !== 'string') continue
    const feature = await readJsonFile<RawFeatureDetail>(featureJsonPath(cfabDir, epicSlug, entry.slug))
    if (!feature) continue
    features.push({
      slug: entry.slug,
      name: feature.name ?? entry.name,
      status: feature.status ?? entry.status ?? 'defined',
      type: feature.type ?? entry.type ?? 'standard',
      quest_refs: asArray(feature.quest_refs)
        .map((ref) => asString(asObject(ref)?.slug))
        .filter((slug): slug is string => slug !== null),
      depends_on: stringList(feature.depends_on)
    })
  }

  return {
    slug: detail.slug,
    name: detail.name,
    status: detail.status ?? 'active',
    features,
    quests: (asArray(detail.quests) as RawQuestSummary[])
      .filter((q) => typeof asObject(q)?.slug === 'string')
      .map((q) => ({ slug: q.slug, name: q.name ?? q.slug, status: q.status ?? 'pending' }))
  }
}

// ---------------------------------------------------------------------
// Quests
// ---------------------------------------------------------------------

export async function getQuest(
  cfabDir: string,
  epicSlug: string,
  questSlug: string
): Promise<Quest | null> {
  const detail = await readJsonFile<RawQuestDetail>(questJsonPath(cfabDir, epicSlug, questSlug))
  if (!detail) return null

  const goalContent = await readMarkdownFile(questGoalPath(cfabDir, epicSlug, questSlug))

  const shardMap: ShardSummary[] = (detail.shard_map ?? []).map((s) => ({
    slug: s.slug,
    question: s.question,
    status: (s.status ?? 'pending') as ShardSummary['status'],
    priority: s.priority ?? 1,
    depends_on: s.depends_on ?? [],
    completed_at: s.completed_at
  }))

  return {
    slug: detail.slug,
    name: detail.name,
    status: detail.status ?? 'pending',
    goal_summary: detail.goal_summary ?? '',
    goal_content: goalContent,
    shard_map: shardMap,
    referenced_by_features: detail.referenced_by_features ?? [],
    related_projects: detail.related_projects ?? [],
    related_systems: detail.related_systems ?? [],
    created_at: detail.created_at,
    updated_at: detail.updated_at
  }
}

export async function getGrail(
  cfabDir: string,
  epicSlug: string,
  questSlug: string
): Promise<GrailDocument> {
  const result = await readArtifact(questGrailPath(cfabDir, epicSlug, questSlug))
  return { quest_slug: questSlug, content: result.content, exists: result.exists }
}

export async function getShard(
  cfabDir: string,
  epicSlug: string,
  questSlug: string,
  shardSlug: string
): Promise<ShardDocument | null> {
  const quest = await getQuest(cfabDir, epicSlug, questSlug)
  if (!quest) return null

  const shardInfo = quest.shard_map.find((s) => s.slug === shardSlug)
  if (!shardInfo) return null

  const result = await readArtifact(questShardPath(cfabDir, epicSlug, questSlug, shardSlug))
  return {
    slug: shardSlug,
    question: shardInfo.question,
    status: shardInfo.status,
    content: result.content,
    exists: result.exists
  }
}

// ---------------------------------------------------------------------
// Features
// ---------------------------------------------------------------------

export async function getFeature(
  cfabDir: string,
  epicSlug: string,
  featureSlug: string
): Promise<Feature | null> {
  const detail = await readJsonFile<RawFeatureDetail>(featureJsonPath(cfabDir, epicSlug, featureSlug))
  if (!detail) return null

  const frdContent = await readMarkdownFile(featureFrdPath(cfabDir, epicSlug, featureSlug))

  const questRefs: QuestRef[] = (detail.quest_refs ?? []).map((qr) => ({
    slug: qr.slug,
    status: qr.status ?? '',
    provides: qr.provides ?? '',
    grail_path: qr.grail_path ?? ''
  }))

  const rds: RDSummary[] = (detail.rds ?? []).map((rd) => ({
    slug: rd.slug,
    name: rd.name,
    scope: rd.scope ?? '',
    layer: rd.layer ?? '',
    status: rd.status ?? '',
    path: rd.path ?? ''
  }))

  const plans: PlanSummary[] = (detail.plans ?? []).map((p) => ({
    slug: p.slug,
    name: p.name,
    rd_slug: p.rd_slug ?? '',
    status: p.status ?? '',
    path: p.path ?? '',
    // `requirements` is the current on-disk field name; `stories` is kept
    // only as a fallback for pre-migration data (see RawPlanEntry).
    stories: p.requirements ?? p.stories ?? 0,
    executed: p.executed ?? false
  }))

  const factoryRuns = mapFactoryRuns(detail.factory_runs)

  return {
    slug: detail.slug,
    name: detail.name,
    status: detail.status ?? 'draft',
    type: detail.type as Feature['type'],
    size: detail.size,
    size_details: detail.size_details,
    frd_content: frdContent,
    quest_refs: questRefs,
    related_projects: detail.related_projects ?? [],
    related_systems: detail.related_systems ?? [],
    related_integrations: detail.related_integrations ?? [],
    rds,
    plans,
    factory_runs: factoryRuns,
    created_at: detail.created_at,
    updated_at: detail.updated_at
  }
}

export async function getRD(
  cfabDir: string,
  epicSlug: string,
  featureSlug: string,
  rdSlug: string
): Promise<DocumentContent> {
  const absolutePath = rdPath(cfabDir, epicSlug, featureSlug, rdSlug)
  const result = await readArtifact(absolutePath)
  return {
    path: toRelative(planningDir(cfabDir), absolutePath),
    content: result.content,
    exists: result.exists
  }
}

export async function getPlan(
  cfabDir: string,
  epicSlug: string,
  featureSlug: string,
  planSlug: string
): Promise<DocumentContent> {
  const absolutePath = planPath(cfabDir, epicSlug, featureSlug, planSlug)
  const result = await readArtifact(absolutePath)
  return {
    path: toRelative(planningDir(cfabDir), absolutePath),
    content: result.content,
    exists: result.exists
  }
}

export async function getReport(
  cfabDir: string,
  epicSlug: string,
  featureSlug: string,
  runId: string,
  reportType: ReportType
): Promise<DocumentContent> {
  const absolutePath = reportPath(cfabDir, epicSlug, featureSlug, runId, reportType)
  const result = await readArtifact(absolutePath)
  return {
    path: toRelative(planningDir(cfabDir), absolutePath),
    content: result.content,
    exists: result.exists
  }
}
