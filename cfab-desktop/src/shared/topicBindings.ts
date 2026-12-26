// The queryKey<->topic binding table (RD d4-watcher-topics R6) -- the
// executable half `useTopic` (R5) drives, plus the documentation-artifact
// BINDING_TABLE. Authored verbatim from the RD's normative binding table
// so every panel FRD (D:10-D:15) reads one single-sourced artifact.
//
// Lives in `src/shared/` because it is consumed from BOTH processes: the
// renderer hooks (`useTopic`/`topicSubscription`) resolve invalidations
// here, while the main process re-exports it via `watch/topicMap.ts`.
// Physically shared placement (rather than a renderer import reaching into
// `src/main/`) keeps each composite tsconfig project's file list closed
// over its own include globs -- `tsc -b` (M-15) fails with TS6307
// otherwise. Import-free of `node:*`/`electron`; every function is a pure
// string transform.

// ---------------------------------------------------------------------
// The frozen queryKey vocabulary (ui-port grail's Frozen Hook Surface).
// Represented as plain string arrays -- the same shape TanStack Query's
// `queryKey`/`invalidateQueries({queryKey})` uses, so a future panel FRD
// (D:10-D:15) that adopts a real query-cache library can pass its
// `invalidateQueries` straight through the `Invalidation` shapes below
// with zero adaptation.
// ---------------------------------------------------------------------

export type QueryKey = readonly string[]

/**
 * One row of the RD's normative binding table (R6). Purely descriptive --
 * `queryKeyShape` documents the frozen shape (with its real param names) the
 * way the RD's table does; the executable half is `queryKeysForTopic` below,
 * which every row here has a matching arm in (except `retired`/`nonTopic`
 * rows, which intentionally have none).
 */
export interface BindingRow {
  /** The frozen queryKey shape, e.g. `"['project', projectId]"`. */
  queryKeyShape: string
  /** The watcher topic(s) that invalidate it, or `null` for a retired/non-topic row. */
  topic: string | null
  consumingPanel: string
  notes?: string
  /** `true` for a row the RD marks retired -- no topic fires for it (superseded UI removed). */
  retired?: boolean
  /** `true` for a row backed by something other than a watcher topic (SessionRegistry, a plain CLI read). */
  nonTopic?: boolean
}

/**
 * The binding table, authored in full and verbatim from the RD's
 * "Requirements #6" table -- every frozen queryKey bound to its topic(s),
 * retired/non-topic rows marked explicitly. This array is the documentation
 * artifact the RD's acceptance criteria calls for; `queryKeysForTopic` below
 * is the same table made executable for `useTopic`.
 */
export const BINDING_TABLE: readonly BindingRow[] = [
  { queryKeyShape: "['projects']", topic: 'knowledge/*', consumingPanel: 'D10', notes: 'any knowledge write' },
  { queryKeyShape: "['project', id]", topic: 'knowledge/{project}/*', consumingPanel: 'D10', notes: 'project-scoped' },
  {
    queryKeyShape: "['code-map', projectId]",
    topic: 'knowledge/{project}/code-map/*',
    consumingPanel: 'D10',
    notes: 'invalidate via this sub-scope topic'
  },
  {
    queryKeyShape: "['document', projectId, docPath]",
    topic: 'file:{resolved doc path} ∪ knowledge/{project}/*',
    consumingPanel: 'D10',
    notes: 'precise open-doc topic; project topic as coarse fallback'
  },
  {
    queryKeyShape: "['system', projectId, slug]",
    topic: 'knowledge/{project}/*',
    consumingPanel: 'D10',
    notes: 'system doc under the project subtree'
  },
  {
    queryKeyShape: "['integrations']",
    topic: 'knowledge/*',
    consumingPanel: 'D10',
    notes: 'integrations live under the knowledge subtree (knowledge/integrations/* sub-scope)'
  },
  {
    queryKeyShape: "['integration', id]",
    topic: 'knowledge/integrations/*',
    consumingPanel: 'D10',
    notes: 'derived sub-scope of knowledge/*'
  },
  {
    queryKeyShape: "['staleness', projectId]",
    topic: 'knowledge/{project}',
    consumingPanel: 'D10',
    notes: 'replaces the 30s poll + useInvalidateStaleness'
  },
  {
    queryKeyShape: "['test-config', projectId]",
    topic: 'knowledge/{project}/*',
    consumingPanel: 'D10',
    notes: 'pure store read'
  },
  {
    queryKeyShape: "['test-config-view', projectId]",
    topic: 'knowledge/{project}/*',
    consumingPanel: 'D10',
    notes: 'the CLI view (show test-config) the test-config tab edits from'
  },
  { queryKeyShape: "['epics']", topic: 'planning/*', consumingPanel: 'D11', notes: 'any planning write' },
  {
    queryKeyShape: "['epic', slug]",
    topic: 'planning/{epic}',
    consumingPanel: 'D11',
    notes: 'bubbles from child quest/feature writes that touch epic.json'
  },
  { queryKeyShape: "['roadmaps']", topic: 'planning/*', consumingPanel: 'roadmaps', notes: 'the shared roadmap list' },
  {
    queryKeyShape: "['roadmap', epicSlug, slug]",
    topic: 'planning/{epic} ∪ factory/runs/*',
    consumingPanel: 'roadmaps',
    notes: 'a run heartbeat refetches; the main-process cache answers unless the unfinished-run set changed'
  },
  {
    queryKeyShape: "['roadmap', epicSlug, slug, 'log']",
    topic: 'planning/{epic}/roadmaps/{roadmap}/*',
    consumingPanel: 'roadmaps'
  },
  {
    queryKeyShape: "['roadmap-doc', epicSlug, slug, name]",
    topic: 'planning/{epic}/roadmaps/{roadmap}/*',
    consumingPanel: 'roadmaps',
    notes: 'outside the roadmap prefix, so a run heartbeat never re-reads the open document'
  },
  {
    queryKeyShape: "['feature', epicSlug, featureSlug, 'roadmap-items']",
    topic: 'planning/{epic}',
    consumingPanel: 'roadmaps',
    notes: 'a roadmap write anywhere in the epic can move the feature chip'
  },
  {
    queryKeyShape: "['quest', epicSlug, questSlug]",
    topic: 'planning/{epic}/quests/{quest}/*',
    consumingPanel: 'D11'
  },
  {
    queryKeyShape: "['grail', epicSlug, questSlug]",
    topic: 'file:{grail path} ∪ planning/{epic}/quests/{quest}/*',
    consumingPanel: 'D11',
    notes: 'live-reload of the open grail; quest topic for status'
  },
  {
    queryKeyShape: "['shard', epicSlug, questSlug, shardSlug]",
    topic: 'file:{shard path} ∪ planning/{epic}/quests/{quest}/*',
    consumingPanel: 'D11'
  },
  {
    queryKeyShape: "['feature', epicSlug, featureSlug]",
    topic: 'planning/{epic}/features/{feature}/*',
    consumingPanel: 'D11'
  },
  {
    queryKeyShape: "['rd', epicSlug, featureSlug, rdSlug]",
    topic: 'file:{rd path} ∪ planning/{epic}/features/{feature}/*',
    consumingPanel: 'D11'
  },
  {
    queryKeyShape: "['plan', epicSlug, featureSlug, planSlug]",
    topic: 'file:{plan path} ∪ planning/{epic}/features/{feature}/*',
    consumingPanel: 'D11'
  },
  {
    queryKeyShape: "['report', epicSlug, featureSlug, runId, reportType]",
    topic: 'file:{artifact path} ∪ factory/runs/{run}/*',
    consumingPanel: 'D11↔D12',
    notes: 'reports live under factory/runs/{run}/; the planning↔factory join'
  },
  {
    queryKeyShape: "['factory','runs']",
    topic: 'factory/runs/*',
    consumingPanel: 'D12',
    notes: 'replaces adaptive 3s/30s poll + SSE'
  },
  {
    queryKeyShape: "['factory','runs', runId]",
    topic: 'factory/runs/{run}/*',
    consumingPanel: 'D12',
    notes: 'replaces the run WebSocket (Transport Contract A / R9)'
  },
  {
    queryKeyShape: "['factory','plans']",
    topic: null,
    consumingPanel: '—',
    retired: true,
    notes: 'launch UI retired (locked D12)'
  },
  {
    queryKeyShape: "['factory','branches', projectRoot]",
    topic: null,
    consumingPanel: '—',
    retired: true,
    notes: 'cli.listBranches, retires with launch dialog -- not a store read'
  },
  { queryKeyShape: "['branch','current']", topic: 'branch', consumingPanel: 'D7', notes: 'StatusBar BranchIndicator' },
  { queryKeyShape: "['branches']", topic: 'branch', consumingPanel: 'D7' },
  {
    queryKeyShape: '(useSwitchBranch -- invalidate ALL)',
    topic: 'branch → store:reloaded',
    consumingPanel: 'D7',
    notes: 'not a topic invalidation; the global clean-reload (R3)'
  },
  {
    queryKeyShape: "['source-tree', projectId] (D13-owned; not a ui-port frozen key)",
    topic: 'source:{projectId}',
    consumingPanel: 'D13',
    notes:
      'on-demand shallow source-root watch (added 2026-07-06) -- the code-navigator FileTree re-lists on a ' +
      'coalesced dir-level event; the queryKey name is D13’s to finalize'
  },
  {
    queryKeyShape: "['git', projectId, ...]",
    topic: 'git:{projectId}',
    consumingPanel: 'Code',
    notes: "the project's git metadata (HEAD, index, local branch refs) changed; refreshes every git view of it"
  },
  {
    queryKeyShape: "['terminal','sessions']",
    topic: null,
    consumingPanel: 'D8/D9',
    nonTopic: true,
    notes: 'session lifecycle is SessionRegistry (D6), not WatcherService -- listed to draw the boundary'
  }
]

// ---------------------------------------------------------------------
// Invalidation targets (R6 executable half) -- what `useTopic` (R5) calls
// on a coalesced event. Two shapes because the frozen queryKey shape isn't
// always a prefix of the topic's own parametrization (e.g. `report`'s runId
// sits at index 3, not index 0) -- `predicate` mirrors the same
// `invalidateQueries({predicate})` escape hatch a real query-cache library
// exposes, so this stays a drop-in for whichever one a later panel FRD adopts.
// ---------------------------------------------------------------------

export interface PrefixInvalidation {
  kind: 'prefix'
  queryKey: QueryKey
}

export interface PredicateInvalidation {
  kind: 'predicate'
  /** Documents which frozen queryKey shape this predicate targets. */
  queryKeyShape: string
  matches: (queryKey: readonly unknown[]) => boolean
}

export type Invalidation = PrefixInvalidation | PredicateInvalidation

function prefix(...queryKey: string[]): PrefixInvalidation {
  return { kind: 'prefix', queryKey }
}

/**
 * The reverse lookup `useTopic` (R5) drives: given a concrete, already-fired
 * topic name, which queryKey(s)/predicate(s) does it invalidate? Implements
 * the ancestor-bubbling rule's *consuming* half -- WatcherService (R1) does
 * the *producing* half by firing every ancestor topic on a write, so a
 * subscriber at any level receives its own `topic:<name>` event and this
 * function only ever needs to resolve the single topic it was asked about,
 * never walk ancestors itself.
 *
 * `file:{path}` topics have no generic row here on purpose -- no row in the
 * binding table above is keyed by `file:{path}` alone (it only appears via
 * `∪` unions on specific entity rows, e.g. `['document', ...]` /
 * `['grail', ...]`), because a bare path cannot be parsed back into which of
 * several same-shaped frozen keys it belongs to (a `.md` under `rds/` vs.
 * `plans/` is only disambiguable by the resolver that built the path in the
 * first place). The panel that opened a `file:{path}` subscription already
 * knows exactly which queryKey it wants invalidated -- `useTopic`'s optional
 * `queryKeys` parameter is exactly this caller-supplied escape hatch (R5).
 */
export function queryKeysForTopic(topic: string): Invalidation[] {
  if (topic === 'knowledge/*') {
    return [prefix('projects'), prefix('integrations')]
  }
  if (topic === 'knowledge/integrations/*') {
    return [prefix('integration')]
  }
  const codeMapMatch = /^knowledge\/([^/]+)\/code-map\/\*$/.exec(topic)
  if (codeMapMatch) {
    return [prefix('code-map', codeMapMatch[1])]
  }
  const projectMatch = /^knowledge\/([^/]+)\/\*$/.exec(topic)
  if (projectMatch) {
    const projectId = projectMatch[1]
    return [
      prefix('project', projectId),
      prefix('document', projectId),
      prefix('system', projectId),
      prefix('staleness', projectId),
      prefix('test-config', projectId),
      prefix('test-config-view', projectId)
    ]
  }

  if (topic === 'planning/*') {
    return [prefix('epics'), prefix('roadmaps')]
  }
  const roadmapMatch = /^planning\/([^/]+)\/roadmaps\/([^/]+)\/\*$/.exec(topic)
  if (roadmapMatch) {
    const [, epicSlug, slug] = roadmapMatch
    return [prefix('roadmap', epicSlug, slug, 'log'), prefix('roadmap-doc', epicSlug, slug)]
  }
  const questMatch = /^planning\/([^/]+)\/quests\/([^/]+)\/\*$/.exec(topic)
  if (questMatch) {
    const [, epicSlug, questSlug] = questMatch
    return [prefix('quest', epicSlug, questSlug), prefix('grail', epicSlug, questSlug), prefix('shard', epicSlug, questSlug)]
  }
  const featureMatch = /^planning\/([^/]+)\/features\/([^/]+)\/\*$/.exec(topic)
  if (featureMatch) {
    const [, epicSlug, featureSlug] = featureMatch
    return [
      prefix('feature', epicSlug, featureSlug),
      prefix('rd', epicSlug, featureSlug),
      prefix('plan', epicSlug, featureSlug),
      prefix('report', epicSlug, featureSlug)
    ]
  }
  const epicMatch = /^planning\/([^/]+)$/.exec(topic)
  if (epicMatch) {
    const epicSlug = epicMatch[1]
    return [
      prefix('epic', epicSlug),
      prefix('roadmap', epicSlug),
      {
        kind: 'predicate',
        queryKeyShape: "['feature', epicSlug, featureSlug, 'roadmap-items']",
        matches: (key) => key[0] === 'feature' && key[1] === epicSlug && key[3] === 'roadmap-items'
      }
    ]
  }

  if (topic === 'factory/runs/*') {
    return [prefix('factory', 'runs')]
  }
  const runMatch = /^factory\/runs\/([^/]+)\/\*$/.exec(topic)
  if (runMatch) {
    const runId = runMatch[1]
    return [
      prefix('factory', 'runs', runId),
      {
        kind: 'predicate',
        queryKeyShape: "['report', epicSlug, featureSlug, runId, reportType]",
        // `runId` sits at index 3 of the frozen `report` key, not a prefix
        // position -- the RD's own D11<->D12 join note (report rows live
        // under `factory/runs/{run}/`, keyed by planning coordinates).
        matches: (key) => key[0] === 'report' && key[3] === runId
      }
    ]
  }

  if (topic === 'branch') {
    return [prefix('branch', 'current'), prefix('branches')]
  }

  const sourceMatch = /^source:(.+)$/.exec(topic)
  if (sourceMatch) {
    return [prefix('source-tree', sourceMatch[1])]
  }

  const gitMatch = /^git:(.+)$/.exec(topic)
  if (gitMatch) {
    return [prefix('git', gitMatch[1])]
  }

  // `file:{path}` and anything unrecognized: no table-driven invalidation.
  // `file:{path}` subscribers pass their own `queryKeys` to `useTopic`;
  // anything else is an unclassified topic name, which is a caller bug, not
  // a crash (mirrors R8's "malformed input degrades" discipline).
  return []
}
