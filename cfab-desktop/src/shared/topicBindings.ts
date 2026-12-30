// Which query keys each watcher topic invalidates. It lives in `shared/` because the renderer hooks use it and
// `main/watch/topicMap.ts` re-exports it: a renderer import from `src/main/` breaks `tsc -b` (TS6307).

/** The array shape of TanStack Query's `queryKey`, so a real query-cache library could take these as they are. */

export type QueryKey = readonly string[]

/** A descriptive row; `queryKeysForTopic` is the executable form. */
export interface BindingRow {
  queryKeyShape: string
  /** Null when no watcher topic applies. */
  topic: string | null
  consumingPanel: string
  notes?: string
  /** Nothing fires for it: the UI it served is gone. */
  retired?: boolean
  /** Fed by something other than a watcher topic. */
  nonTopic?: boolean
}

/** Every query key and the topic that invalidates it. */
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
  { queryKeyShape: "['backlog', projectId, ...]", topic: 'backlogs/{project}/*', consumingPanel: 'backlog', notes: 'list, items and proposals' },
  { queryKeyShape: "['backlog-counts']", topic: 'backlogs/*', consumingPanel: 'backlog', notes: 'the numbers of all projects' },
  {
    queryKeyShape: "['backlog-trail', ...]",
    topic: 'backlogs/* ∪ planning/* ∪ factory/runs/{run}/*',
    consumingPanel: 'backlog',
    notes: 'what a run or a feature did to items'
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

// A predicate is for keys where the topic's id is not a prefix, such as the run id at index 3 of `report`.

export interface PrefixInvalidation {
  kind: 'prefix'
  queryKey: QueryKey
}

export interface PredicateInvalidation {
  kind: 'predicate'
  queryKeyShape: string
  matches: (queryKey: readonly unknown[]) => boolean
}

export type Invalidation = PrefixInvalidation | PredicateInvalidation

function prefix(...queryKey: string[]): PrefixInvalidation {
  return { kind: 'prefix', queryKey }
}

/**
 * The keys one fired topic invalidates. The watcher fires every ancestor topic itself, so none are walked here.
 * `file:` topics match nothing, as a path does not say which key it is: pass `queryKeys` to `useTopic`.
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
    return [
      prefix('epics'),
      prefix('roadmaps'),
      prefix('backlog-trail'),
      {
        kind: 'predicate',
        queryKeyShape: "['backlog', projectId, 'list' | 'item', ...]",
        // An item says whether the feature it is planned for is still there.
        matches: (key) => key[0] === 'backlog' && (key[2] === 'list' || key[2] === 'item')
      }
    ]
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

  const backlogMatch = /^backlogs\/([^/]+)\/\*$/.exec(topic)
  if (backlogMatch) {
    return [prefix('backlog', backlogMatch[1])]
  }
  if (topic === 'backlogs/*') {
    return [prefix('backlog-counts'), prefix('backlog-trail')]
  }

  if (topic === 'factory/runs/*') {
    return [prefix('factory', 'runs')]
  }
  const runMatch = /^factory\/runs\/([^/]+)\/\*$/.exec(topic)
  if (runMatch) {
    const runId = runMatch[1]
    return [
      prefix('factory', 'runs', runId),
      prefix('backlog-trail', 'run', runId),
      {
        kind: 'predicate',
        queryKeyShape: "['report', epicSlug, featureSlug, runId, reportType]",
        // `runId` is at index 3 of the `report` key, so no prefix can match it.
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

  return []
}
