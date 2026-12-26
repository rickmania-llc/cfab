// The frozen planning hook surface (RD d11-planning-panels R7 -- ui-port
// grail "Planning -> D:10" rows). Re-backs `cfab-ui/frontend/src/hooks/
// usePlanning.ts`'s exported hook NAMES (re-implemented, never imported --
// Port-Source Facts) onto `planningStore.ts` (D:3 `store.*` / D:5
// `cli.mutate`) + `useTopic` (D:4) per the queryKey<->topic binding table
// (`src/shared/topicBindings.ts`, the D11 rows already transcribed there) --
// every hook keeps its exact `queryKey` + return shape; only the transport
// underneath changes (no 5-min `staleTime` poll, no manual `useQueryClient`,
// no axios).
//
// Mirrors D:10's `knowledge/hooks/useKnowledge.ts` construction verbatim:
// no query-cache library exists in this scaffold's `package.json`, so
// `usePlanningQuery` below is the same small hand-rolled fetch+state+
// registration hook, wired to the SHARED `hooks/queryRegistry.ts` pub-sub
// client (promoted out of `knowledge/` this same commit, R7) so `useTopic`'s
// (and `useStoreReloaded`'s) invalidations become real refetches -- shared,
// not a second competing registry (see `queryRegistry.ts`'s own header for
// why a per-domain copy would be a bug, not just duplication).
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTopic } from '../../hooks/useTopic'
import { registerQuery } from '../../hooks/queryRegistry'
import type { QueryKey } from '../../../shared/topicBindings'
import type {
  DocumentContent,
  Epic,
  EpicListResponse,
  EpicSelectionData,
  EpicsFilter,
  Feature,
  FeatureSummary,
  GrailDocument,
  Quest,
  ReportType,
  RunMirrorEntry,
  ShardDocument
} from '../../../shared/types/planning'
import type { FeatureRoadmapItems, RoadmapListEntry, RoadmapLog, RoadmapRead, RoadmapView } from '../../../shared/types/roadmap'
import { createReadGuard } from '../../../shared/readGuard'
import { roadmapDocPath } from '../../../shared/roadmap/roadmapPaths'
import * as planningStore from '../planningStore'
import {
  planFilePath,
  questGrailFilePath,
  questShardFilePath,
  rdFilePath,
  reportFilePath
} from '../planningDocPath'

export interface PlanningQueryResult<T> {
  data: T | undefined
  isLoading: boolean
  error: Error | null
  /** Not part of the port's own return shape -- an additive convenience (mirrors `useKnowledge.ts`'s own `refetch`), harmless for a consumer that never calls it. */
  refetch: () => void
}

function toError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err))
}

/** The shared fetch+state+registration core every read hook below is built on -- verbatim structure to `knowledge/hooks/useKnowledge.ts`'s own `useKnowledgeQuery`. */
function usePlanningQuery<T>(
  queryKey: QueryKey,
  fetcher: () => Promise<T>,
  options?: { enabled?: boolean }
): PlanningQueryResult<T> {
  return usePlanningReads<T, T>(queryKey, fetcher, latestRead, options)
}

function latestRead<T>(_shown: T | undefined, read: T): T {
  return read
}

// `reduce` runs only for reads that are shown, so state it carries over never comes from a dropped one.
function usePlanningReads<T, R>(
  queryKey: QueryKey,
  fetcher: () => Promise<R>,
  reduce: (shown: T | undefined, read: R) => T,
  options?: { enabled?: boolean }
): PlanningQueryResult<T> {
  const enabled = options?.enabled ?? true
  const [data, setData] = useState<T>()
  const [isLoading, setIsLoading] = useState(enabled)
  const [error, setError] = useState<Error | null>(null)
  const [readGuard] = useState(createReadGuard)

  const fetcherRef = useRef(fetcher)
  // eslint-disable-next-line react-hooks/refs
  fetcherRef.current = fetcher

  const keySignature = queryKey.join(' ')

  const refetch = useCallback(() => {
    if (!enabled) return
    const shouldShow = readGuard.start(keySignature)
    setIsLoading(true)
    fetcherRef.current().then(
      (read) => {
        if (!shouldShow()) return
        setData((shown) => reduce(shown, read))
        setError(null)
        setIsLoading(false)
      },
      (err: unknown) => {
        if (!shouldShow()) return
        setError(toError(err))
        setIsLoading(false)
      }
    )
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, keySignature])

  useEffect(() => {
    /* eslint-disable-next-line react-hooks/set-state-in-effect */
    refetch()
  }, [refetch])

  useEffect(() => {
    if (!enabled) return undefined
    return registerQuery(queryKey, refetch)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refetch, enabled, keySignature])

  return { data, isLoading, error, refetch }
}

// ---------------------------------------------------------------------
// Read hooks -- one per binding-table row (`src/shared/topicBindings.ts`'s
// D11 rows).
// ---------------------------------------------------------------------

export interface RoadmapQueryResult<T> {
  /** The latest read, `undefined` until the first one answers. */
  read: RoadmapRead<T> | undefined
  /** The last `ok` value, kept through a later `error` so a live update never flashes an error. */
  data: T | undefined
  /** The message of an `error` that arrived after an `ok`. */
  refreshError: string | null
  isLoading: boolean
  refetch: () => void
}

interface RoadmapQueryState<T> {
  key: string
  read: RoadmapRead<T> | undefined
  data: T | undefined
  refreshError: string | null
}

function nextRoadmapState<T>(
  prev: RoadmapQueryState<T> | undefined,
  { key, read }: { key: string; read: RoadmapRead<T> }
): RoadmapQueryState<T> {
  const data = prev?.key === key ? prev.data : undefined
  if (read.state === 'ok') return { key, read, data: read.data, refreshError: null }
  if (read.state === 'error') return { key, read, data, refreshError: data === undefined ? null : read.message }
  return { key, read, data: undefined, refreshError: null }
}

// Built on the shared query core; the last-good state is carried across the reads of one key.
function useRoadmapQuery<T>(
  queryKey: QueryKey,
  fetcher: () => Promise<RoadmapRead<T>>,
  options?: { enabled?: boolean }
): RoadmapQueryResult<T> {
  const keySignature = queryKey.join('\0')
  const query = usePlanningReads(
    queryKey,
    async () => ({
      key: keySignature,
      read: await fetcher().catch((err: unknown): RoadmapRead<T> => ({ state: 'error', message: toError(err).message }))
    }),
    nextRoadmapState<T>,
    options
  )

  const state = query.data?.key === keySignature ? query.data : undefined
  return {
    read: state?.read,
    data: state?.data,
    refreshError: state?.refreshError ?? null,
    isLoading: query.isLoading,
    refetch: query.refetch
  }
}

/** The one shared roadmap list; each surface calls it once and passes entries down. */
export function useRoadmaps(): RoadmapQueryResult<RoadmapListEntry[]> {
  const result = useRoadmapQuery(['roadmaps'], () => planningStore.getRoadmaps())
  useTopic('planning/*')
  return result
}

export function useRoadmap(epicSlug: string, slug: string): RoadmapQueryResult<RoadmapView> {
  const enabled = Boolean(epicSlug && slug)
  const result = useRoadmapQuery(['roadmap', epicSlug, slug], () => planningStore.getRoadmap(epicSlug, slug), { enabled })
  useTopic(`planning/${epicSlug}`, { enabled })
  useTopic('factory/runs/*', { enabled, queryKeys: [['roadmap', epicSlug, slug]] })
  return result
}

export function useRoadmapLog(epicSlug: string, slug: string, options?: { enabled?: boolean }): RoadmapQueryResult<RoadmapLog> {
  const enabled = Boolean(epicSlug && slug) && (options?.enabled ?? true)
  const result = useRoadmapQuery(['roadmap', epicSlug, slug, 'log'], () => planningStore.getRoadmapLog(epicSlug, slug), { enabled })
  useTopic(`planning/${epicSlug}/roadmaps/${slug}/*`, { enabled })
  return result
}

/** A roadmap document's markdown; `not_found` when the file is missing. */
export function useRoadmapDoc(epicSlug: string, slug: string, name: string): RoadmapQueryResult<string> {
  const path = roadmapDocPath(epicSlug, slug, name)
  const enabled = path !== null
  const result = useRoadmapQuery(
    ['roadmap-doc', epicSlug, slug, name],
    async (): Promise<RoadmapRead<string>> => {
      const artifact = await window.cfab.store.readArtifact(path ?? '')
      return artifact.exists ? { state: 'ok', data: artifact.content } : { state: 'not_found', available: [], availableKind: null }
    },
    { enabled }
  )
  // Store `file:` topics never fire, so a document refreshes on its roadmap's topic instead.
  useTopic(`planning/${epicSlug}/roadmaps/${slug}/*`, { enabled })
  return result
}

export function useFeatureRoadmapItems(
  epicSlug: string,
  featureSlug: string,
  options?: { enabled?: boolean }
): RoadmapQueryResult<FeatureRoadmapItems> {
  const enabled = Boolean(epicSlug && featureSlug) && (options?.enabled ?? true)
  const result = useRoadmapQuery(
    ['feature', epicSlug, featureSlug, 'roadmap-items'],
    () => planningStore.getFeatureRoadmapItems(epicSlug, featureSlug),
    { enabled }
  )
  useTopic(`planning/${epicSlug}`, { enabled })
  return result
}

export function useEpics(filter?: EpicsFilter): PlanningQueryResult<EpicListResponse> {
  const result = usePlanningQuery(['epics'], () => planningStore.getEpics(filter))
  useTopic('planning/*')
  return result
}

export function useEpic(slug: string): PlanningQueryResult<Epic | null> {
  const enabled = Boolean(slug)
  const result = usePlanningQuery(['epic', slug], () => planningStore.getEpic(slug), { enabled })
  // Binding table: `['epic', slug]` <- `planning/{epic}` (+ ancestor
  // bubbling from a child quest/feature write that denormalizes into
  // `epic.json` -- WatcherService already fires this bare topic on that
  // write, R1's fan-out; this hook never needs to walk ancestors itself).
  useTopic(`planning/${slug}`, { enabled })
  return result
}

export function useEpicExportData(slug: string): PlanningQueryResult<EpicSelectionData | null> {
  const enabled = Boolean(slug)
  // The ['epic', slug] prefix binding refreshes this key too, so no binding row of its own.
  const result = usePlanningQuery(['epic', slug, 'export'], () => planningStore.getEpicExportData(slug), { enabled })
  useTopic(`planning/${slug}`, { enabled })
  return result
}

export function useQuest(epicSlug: string, questSlug: string): PlanningQueryResult<Quest | null> {
  const enabled = Boolean(epicSlug && questSlug)
  const result = usePlanningQuery(['quest', epicSlug, questSlug], () => planningStore.getQuest(epicSlug, questSlug), {
    enabled
  })
  useTopic(`planning/${epicSlug}/quests/${questSlug}/*`, { enabled })
  return result
}

export function useGrail(epicSlug: string, questSlug: string): PlanningQueryResult<GrailDocument> {
  const enabled = Boolean(epicSlug && questSlug)
  const result = usePlanningQuery(
    ['grail', epicSlug, questSlug],
    () => planningStore.getGrail(epicSlug, questSlug),
    { enabled }
  )
  const grailPath = questGrailFilePath(epicSlug, questSlug)
  useTopic(`file:${grailPath}`, { enabled, queryKeys: [['grail', epicSlug, questSlug]] })
  useTopic(`planning/${epicSlug}/quests/${questSlug}/*`, { enabled })
  return result
}

export function useShard(
  epicSlug: string,
  questSlug: string,
  shardSlug: string
): PlanningQueryResult<ShardDocument | null> {
  const enabled = Boolean(epicSlug && questSlug && shardSlug)
  const result = usePlanningQuery(
    ['shard', epicSlug, questSlug, shardSlug],
    () => planningStore.getShard(epicSlug, questSlug, shardSlug),
    { enabled }
  )
  const shardPath = questShardFilePath(epicSlug, questSlug, shardSlug)
  useTopic(`file:${shardPath}`, { enabled, queryKeys: [['shard', epicSlug, questSlug, shardSlug]] })
  useTopic(`planning/${epicSlug}/quests/${questSlug}/*`, { enabled })
  return result
}

export function useFeature(epicSlug: string, featureSlug: string): PlanningQueryResult<Feature | null> {
  const enabled = Boolean(epicSlug && featureSlug)
  const result = usePlanningQuery(
    ['feature', epicSlug, featureSlug],
    () => planningStore.getFeature(epicSlug, featureSlug),
    { enabled }
  )
  useTopic(`planning/${epicSlug}/features/${featureSlug}/*`, { enabled })
  return result
}

/** A run's mirror listing; the feature topic already refreshes the `['feature', epic, feature]` prefix it sits under. */
export function useRunMirror(
  epicSlug: string,
  featureSlug: string,
  runId: string | null
): PlanningQueryResult<RunMirrorEntry[]> {
  const enabled = Boolean(epicSlug && featureSlug && runId)
  const result = usePlanningQuery(
    ['feature', epicSlug, featureSlug, 'run-mirror', runId ?? ''],
    () => planningStore.listRunMirror(epicSlug, featureSlug, runId ?? ''),
    { enabled }
  )
  useTopic(`planning/${epicSlug}/features/${featureSlug}/*`, { enabled })
  return result
}

export function useRD(
  epicSlug: string,
  featureSlug: string,
  rdSlug: string
): PlanningQueryResult<DocumentContent> {
  const enabled = Boolean(epicSlug && featureSlug && rdSlug)
  const result = usePlanningQuery(
    ['rd', epicSlug, featureSlug, rdSlug],
    () => planningStore.getRD(epicSlug, featureSlug, rdSlug),
    { enabled }
  )
  const path = rdFilePath(epicSlug, featureSlug, rdSlug)
  useTopic(`file:${path}`, { enabled, queryKeys: [['rd', epicSlug, featureSlug, rdSlug]] })
  useTopic(`planning/${epicSlug}/features/${featureSlug}/*`, { enabled })
  return result
}

export function usePlan(
  epicSlug: string,
  featureSlug: string,
  planSlug: string
): PlanningQueryResult<DocumentContent> {
  const enabled = Boolean(epicSlug && featureSlug && planSlug)
  const result = usePlanningQuery(
    ['plan', epicSlug, featureSlug, planSlug],
    () => planningStore.getPlan(epicSlug, featureSlug, planSlug),
    { enabled }
  )
  const path = planFilePath(epicSlug, featureSlug, planSlug)
  useTopic(`file:${path}`, { enabled, queryKeys: [['plan', epicSlug, featureSlug, planSlug]] })
  useTopic(`planning/${epicSlug}/features/${featureSlug}/*`, { enabled })
  return result
}

export function useReport(
  epicSlug: string,
  featureSlug: string,
  runId: string,
  reportType: ReportType
): PlanningQueryResult<DocumentContent> {
  const enabled = Boolean(epicSlug && featureSlug && runId && reportType)
  const result = usePlanningQuery(
    ['report', epicSlug, featureSlug, runId, reportType],
    () => planningStore.getReport(epicSlug, featureSlug, runId, reportType),
    { enabled }
  )
  const path = reportFilePath(epicSlug, featureSlug, runId, reportType)
  useTopic(`file:${path}`, {
    enabled,
    queryKeys: [['report', epicSlug, featureSlug, runId, reportType]]
  })
  useTopic(`factory/runs/${runId}/*`, { enabled, holdAfterTerminal: true })
  return result
}

// ---------------------------------------------------------------------
// Mutation hooks -- re-back onto `cli.mutate`; `isPending` drives the
// caller's `ConfirmDialog` (D:8 R7 pattern). No manual invalidation call
// here (severance item 8) -- the CLI write fires a watcher event, and every
// subscriber's own `useTopic` binding re-reads.
// ---------------------------------------------------------------------

export interface UseUpdateEpicStatusResult {
  updateEpicStatus: (slug: string, status: 'active' | 'archived') => Promise<void>
  isPending: boolean
  error: Error | null
}

export function useUpdateEpicStatus(): UseUpdateEpicStatusResult {
  const [isPending, setIsPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const updateEpicStatus = useCallback(async (slug: string, status: 'active' | 'archived'): Promise<void> => {
    setIsPending(true)
    setError(null)
    try {
      await planningStore.updateEpicStatus(slug, status)
    } catch (err) {
      const wrapped = toError(err)
      setError(wrapped)
      throw wrapped
    } finally {
      setIsPending(false)
    }
  }, [])

  return { updateEpicStatus, isPending, error }
}

export interface UseDeleteEpicResult {
  deleteEpic: (slug: string) => Promise<void>
  isPending: boolean
  error: Error | null
}

export function useDeleteEpic(): UseDeleteEpicResult {
  const [isPending, setIsPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const deleteEpic = useCallback(async (slug: string): Promise<void> => {
    setIsPending(true)
    setError(null)
    try {
      await planningStore.deleteEpic(slug)
    } catch (err) {
      const wrapped = toError(err)
      setError(wrapped)
      throw wrapped
    } finally {
      setIsPending(false)
    }
  }, [])

  return { deleteEpic, isPending, error }
}

export interface UseUpdateFeatureStatusResult {
  updateFeatureStatus: (epicSlug: string, featureSlug: string, status: FeatureSummary['status']) => Promise<void>
  isPending: boolean
  error: Error | null
}

export function useUpdateFeatureStatus(): UseUpdateFeatureStatusResult {
  const [isPending, setIsPending] = useState(false)
  const [error, setError] = useState<Error | null>(null)

  const updateFeatureStatus = useCallback(
    async (epicSlug: string, featureSlug: string, status: FeatureSummary['status']): Promise<void> => {
      setIsPending(true)
      setError(null)
      try {
        await planningStore.updateFeatureStatus(epicSlug, featureSlug, status)
      } catch (err) {
        const wrapped = toError(err)
        setError(wrapped)
        throw wrapped
      } finally {
        setIsPending(false)
      }
    },
    []
  )

  return { updateFeatureStatus, isPending, error }
}
