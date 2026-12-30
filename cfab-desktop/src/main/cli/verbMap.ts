// The verbs the app sends to `cfab`: how their argv is built, and which of them the installed binary has.

import { spawnCfab } from './spawn'
import { parseCliOutput } from './envelope'
import { backlogCall, isBacklogVerb, type BacklogVerb } from './backlogVerbs'
import type {
  BranchCreateArgs,
  BranchInfo,
  BranchNameArgs,
  BranchRenameArgs,
  BranchSwitchArgs,
  CliMutateArgsMap,
  CliMutateVerb,
  ConfigOverrideSetArgs,
  ConfigProjectRootsSetArgs,
  EpicSlugArgs,
  FeatureRefArgs,
  MarkExecutedArgs,
  QuestRefArgs,
  RunCancelCleanupArgs,
  RunCleanupArgs,
  TestConfigSetArgs,
  VerbCapabilityMap
} from '../../shared/types/cli'
import type { ExportArgs, ImportApplyArgs, ImportPreviewArgs } from '../../shared/types/bundle'

interface VerbMapEntry {
  /** The UI action that uses the verb; a label only. */
  hook: string
  /** The verb's name; for mutate entries, a `CliMutateVerb`. */
  verb: string
  /** The command tokens the probe runs with `--help`; not always the name (`import preview` is `import`). */
  argvBase: readonly string[]
  /** Probed instead, when having the command itself is not enough. */
  probe?: readonly string[]
  kind: 'mutate' | 'read'
  /** A note on the CLI work the verb depends on; availability comes from the probe, not from this. */
  d1Dependency: string
}

/** The older `cfab backlog` lacks what the app needs beside a write, so the newest command stands for the group. */
function backlogEntry(verb: BacklogVerb, command: string): VerbMapEntry {
  return {
    hook: 'the backlog of a project', verb, argvBase: ['backlog', command], probe: ['backlog', 'counts'], kind: 'mutate',
    d1Dependency: 'planning from a backlog and comparing lists'
  }
}

export const VERB_MAP: readonly VerbMapEntry[] = [
  {
    hook: 'useUpdateEpicStatus (archive)',
    verb: 'archive-epic',
    argvBase: ['archive-epic'],
    kind: 'mutate',
    d1Dependency: 'none (present; one-way, non-idempotent-guarded)'
  },
  {
    hook: 'useUpdateEpicStatus (unarchive)',
    verb: 'unarchive-epic',
    argvBase: ['unarchive-epic'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 4 (unarchive-epic)'
  },
  {
    hook: 'useDeleteEpic',
    verb: 'delete-epic',
    argvBase: ['delete-epic'],
    kind: 'mutate',
    d1Dependency: 'none (present; refuses while >=1 quest/feature, exit 1)'
  },
  {
    hook: 'useUpdateFeatureStatus',
    verb: 'mark-executed',
    argvBase: ['mark-executed'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 4 (guarded status transition) -- closest shipped analog to the RD\'s "feature status set"; confirm full status coverage as D:1 lands'
  },
  {
    hook: '(quest archive/unarchive)',
    verb: 'archive-quest',
    argvBase: ['archive-quest'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 4 (if the app archives at quest granularity -- grail OQ3)'
  },
  {
    hook: '(quest archive/unarchive)',
    verb: 'unarchive-quest',
    argvBase: ['unarchive-quest'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 4 (if the app archives at quest granularity -- grail OQ3)'
  },
  {
    hook: '(feature archive/unarchive)',
    verb: 'archive-feature',
    argvBase: ['archive-feature'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 4 (if the app archives at feature granularity -- grail OQ3)'
  },
  {
    hook: '(feature archive/unarchive)',
    verb: 'unarchive-feature',
    argvBase: ['unarchive-feature'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 4 (if the app archives at feature granularity -- grail OQ3)'
  },
  {
    hook: 'useUpdateTestConfig',
    verb: 'testconfig set',
    argvBase: ['testconfig', 'set'],
    kind: 'mutate',
    d1Dependency: 'cross-check shipped knowledge write surface; D:1 if absent'
  },
  {
    hook: 'useCancelFactoryRun',
    verb: 'run cancel',
    argvBase: ['run', 'cancel'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 5 (thin wrapper -> factory_bookkeeping; best-effort exit-0)'
  },
  {
    hook: 'useCleanupFactoryRun',
    verb: 'run cleanup',
    argvBase: ['run', 'cleanup'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 5'
  },
  {
    hook: 'useSwitchBranch',
    verb: 'branch switch',
    argvBase: ['branch', 'switch'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 3'
  },
  {
    hook: 'useCreateBranch',
    verb: 'branch create',
    argvBase: ['branch', 'create'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 3'
  },
  {
    hook: 'useDeleteBranch',
    verb: 'branch delete',
    argvBase: ['branch', 'delete'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 3 (kills the interactive click.confirm -- non-interactive by construction)'
  },
  {
    hook: 'useRenameBranch',
    verb: 'branch rename',
    argvBase: ['branch', 'rename'],
    kind: 'mutate',
    d1Dependency: 'D:1 item 3'
  },
  {
    hook: 'useCurrentBranch / useBranches',
    verb: 'branch list',
    argvBase: ['branch', 'list'],
    kind: 'read',
    d1Dependency: 'D:1 item 3'
  },
  {
    hook: 'useCurrentBranch / useBranches',
    verb: 'branch current',
    argvBase: ['branch', 'current'],
    kind: 'read',
    d1Dependency: 'D:1 item 3'
  },
  {
    hook: 'ProjectOverview Locate…',
    verb: 'config override set',
    argvBase: ['config', 'override', 'set'],
    kind: 'mutate',
    d1Dependency: 'portable-project-paths (machine-local config; writes outside the store)'
  },
  {
    hook: 'SettingsDialog Project roots (save)',
    verb: 'config project-roots set',
    argvBase: ['config', 'project-roots', 'set'],
    kind: 'mutate',
    d1Dependency: 'portable-project-paths (machine-local config; writes outside the store)'
  },
  {
    hook: 'SettingsDialog Project roots (load)',
    verb: 'config show',
    argvBase: ['config', 'show'],
    kind: 'read',
    d1Dependency: 'portable-project-paths'
  },
  {
    hook: 'NavigatorHeader Export… / EpicCard Export',
    verb: 'export',
    argvBase: ['export'],
    kind: 'mutate',
    d1Dependency: 'knowledge-export-import (export verb)'
  },
  {
    hook: 'NavigatorHeader / PlanningBoard Import… (preview)',
    verb: 'import preview',
    argvBase: ['import'],
    kind: 'mutate',
    d1Dependency: 'knowledge-export-import (import verb)'
  },
  {
    hook: 'NavigatorHeader / PlanningBoard Import… (apply)',
    verb: 'import apply',
    argvBase: ['import'],
    kind: 'mutate',
    d1Dependency: 'knowledge-export-import (import verb)'
  },
  {
    hook: 'the backlog of a project',
    verb: 'backlog counts',
    argvBase: ['backlog', 'counts'],
    kind: 'read',
    d1Dependency: 'planning from a backlog and comparing lists'
  },
  backlogEntry('backlogAdd', 'add'),
  backlogEntry('backlogChange', 'change'),
  backlogEntry('backlogDismiss', 'dismiss'),
  backlogEntry('backlogClose', 'close'),
  backlogEntry('backlogReopen', 'reopen'),
  backlogEntry('backlogMerge', 'merge'),
  backlogEntry('backlogUnmerge', 'unmerge'),
  backlogEntry('backlogMarkdown', 'markdown'),
  backlogEntry('backlogCompare', 'compare'),
  backlogEntry('backlogGather', 'gather'),
  backlogEntry('backlogDecide', 'decide'),
  backlogEntry('backlogAccept', 'accept'),
  backlogEntry('backlogDiscard', 'discard'),
  backlogEntry('backlogAnswer', 'answer'),
] as const

/**
 * Verbs that get `cli:progress` start/end events and the long spawn timeout instead of the warm one.
 * `branch create` copies the whole active branch, and a timeout kill mid-copy leaves a half-made branch behind.
 */
export const LONG_RUNNING_VERBS: ReadonlySet<CliMutateVerb> = new Set<CliMutateVerb>([
  'branch switch',
  'branch create',
  'export',
  'import preview',
  'import apply',
  'backlogGather',
  'backlogAccept'
])

/** Mutate verbs whose success is a `data` envelope rather than `post_cascade`. */
export const DATA_RESULT_VERBS: ReadonlySet<CliMutateVerb> = new Set<CliMutateVerb>([
  'export', 'import preview', 'backlogMarkdown', 'backlogAnswer'
])

/** Builds the argv of a `cli.mutate` call from its typed args: always an array, never a shell string. */
export function buildMutateArgv<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): string[] {
  if (isBacklogVerb(verb)) return [...backlogCall(verb, args).words]
  const other = verb as Exclude<CliMutateVerb, BacklogVerb>
  switch (other) {
    case 'archive-epic':
    case 'unarchive-epic':
    case 'delete-epic': {
      const a = args as EpicSlugArgs
      return [verb, a.slug]
    }
    case 'archive-feature':
    case 'unarchive-feature': {
      const a = args as FeatureRefArgs
      return [verb, a.epicSlug, a.featureSlug]
    }
    case 'archive-quest':
    case 'unarchive-quest': {
      const a = args as QuestRefArgs
      return [verb, a.epicSlug, a.questSlug]
    }
    case 'mark-executed': {
      const a = args as MarkExecutedArgs
      return ['mark-executed', a.epicSlug, a.featureSlug]
    }
    case 'branch switch': {
      const a = args as BranchSwitchArgs
      const argv = ['branch', 'switch', a.name]
      if (a.force) argv.push('--force')
      return argv
    }
    case 'branch create': {
      const a = args as BranchCreateArgs
      const argv = ['branch', 'create', a.name]
      if (a.description) argv.push('--description', a.description)
      if (a.empty) argv.push('--empty')
      return argv
    }
    case 'branch delete': {
      const a = args as BranchNameArgs
      return ['branch', 'delete', a.name]
    }
    case 'branch rename': {
      const a = args as BranchRenameArgs
      return ['branch', 'rename', a.oldName, a.newName]
    }
    case 'run cancel': {
      const a = args as RunCancelCleanupArgs
      const argv = ['run', 'cancel', a.runId]
      if (a.keepWorktree) argv.push('--keep-worktree')
      return argv
    }
    case 'run cleanup': {
      const a = args as RunCleanupArgs
      const argv = ['run', 'cleanup', a.runId]
      if (a.keepWorktree) argv.push('--keep-worktree')
      if (a.force) argv.push('--force')
      return argv
    }
    case 'testconfig set': {
      const a = args as TestConfigSetArgs
      // The config goes to stdin (`buildMutateStdin`), never into argv.
      const argv = ['testconfig', 'set', a.projectId, '--config-file', '-']
      if (a.baseToken !== undefined) argv.push('--base-token', a.baseToken)
      return argv
    }
    case 'config override set': {
      const a = args as ConfigOverrideSetArgs
      return ['config', 'override', 'set', '--', a.projectId, a.path]
    }
    case 'config project-roots set': {
      const a = args as ConfigProjectRootsSetArgs
      return ['config', 'project-roots', 'set', '--', ...a.roots]
    }
    case 'export': {
      const a = args as ExportArgs
      const argv = ['export']
      if (a.kind === 'epic') {
        argv.push('--epic', a.epic)
        if (a.features.length > 0) argv.push('--features', a.features.join(','))
        if (a.quests.length > 0) argv.push('--quests', a.quests.join(','))
        if (a.encrypt) argv.push('--encrypt')
        argv.push('--force', '--out', a.out)
        return argv
      }
      if (a.allProjects) argv.push('--all-projects')
      else if (a.projects.length > 0) argv.push('--projects', a.projects.join(','))
      if (a.includePlanning) argv.push('--include-planning')
      if (a.allowResidue) argv.push('--allow-residue')
      if (a.encrypt) argv.push('--encrypt')
      // The native save dialog has already confirmed any overwrite.
      argv.push('--force', '--out', a.out)
      return argv
    }
    case 'import preview': {
      const a = args as ImportPreviewArgs
      return ['import', '--preview', '--', a.file]
    }
    case 'import apply': {
      const a = args as ImportApplyArgs
      const mode = a.mode === 'replace-all' ? ['--replace-all'] : a.mode === 'replace-newer' ? ['--replace-newer'] : ['--decisions', '-']
      return ['import', ...mode, '--', a.file]
    }
    default: {
      // A new `CliMutateVerb` without a case here fails the type check.
      const exhaustive: never = other
      throw new Error(`buildMutateArgv: unhandled verb ${String(exhaustive)}`)
    }
  }
}

/** The stdin body of the verbs that take their payload there, else `undefined`. */
export function buildMutateStdin<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): string | Uint8Array | undefined {
  if (isBacklogVerb(verb)) return backlogCall(verb, args).stdin
  if (verb === 'testconfig set') {
    return JSON.stringify((args as TestConfigSetArgs).config)
  }
  if (verb === 'import apply') {
    const a = args as ImportApplyArgs
    if (a.mode === 'decisions') return JSON.stringify(a.decisions ?? { projects: {}, integrations: {}, planning: 'skip' })
  }
  return undefined
}

/**
 * The bundle password travels in the environment only. An `undefined` value removes the key, so a password
 * set in the launching shell does not reach an import that was not given one.
 */
export function buildMutateEnv<V extends CliMutateVerb>(
  verb: V,
  args: CliMutateArgsMap[V]
): Record<string, string | undefined> | undefined {
  if (verb === 'import preview' || verb === 'import apply') {
    return { CFAB_BUNDLE_PASSWORD: (args as ImportPreviewArgs | ImportApplyArgs).password }
  }
  return undefined
}

/**
 * Asks whether the binary has a command, without running it: Click resolves the name before it reads `--help`,
 * so an unknown one exits 3 with `UNKNOWN_VERB` and a known one only prints help. Any other outcome counts as present.
 */
export async function probeVerb(argvTokens: readonly string[], cfabDir?: string): Promise<boolean> {
  const raw = await spawnCfab([...argvTokens, '--help'], { cfabDir })
  if (raw.exitCode === 3) {
    const parsed = parseCliOutput(raw.stdout, argvTokens.join(' '))
    if (parsed.kind === 'error' && parsed.code === 'UNKNOWN_VERB') return false
  }
  return true
}

/** Probes every mapped command once and all at the same time; this backs `cli.capabilities()`. */
export async function probeCapabilities(cfabDir?: string): Promise<VerbCapabilityMap> {
  const map: VerbCapabilityMap = {}
  const probes = new Map<string, Promise<boolean>>()
  const probed = (words: readonly string[]): Promise<boolean> => {
    const key = words.join(' ')
    const probe = probes.get(key) ?? probeVerb(words, cfabDir)
    probes.set(key, probe)
    return probe
  }
  await Promise.all(
    VERB_MAP.map(async (entry) => {
      const available = await probed(entry.probe ?? entry.argvBase)
      map[entry.verb] = { hook: entry.hook, verb: entry.verb, d1Dependency: entry.d1Dependency, available }
    })
  )
  return map
}

/** `branch list` emits its branches as a flat `data` array; a missing or failing verb degrades to `[]`, never a throw. */
export async function fetchBranches(cfabDir?: string): Promise<BranchInfo[]> {
  const raw = await spawnCfab(['branch', 'list'], { cfabDir })
  const parsed = parseCliOutput(raw.stdout, 'branch list')
  if (parsed.kind !== 'data' || !Array.isArray(parsed.data)) return []

  return (parsed.data as Partial<BranchInfo>[]).flatMap((branch) =>
    typeof branch?.name === 'string'
      ? [
          {
            name: branch.name,
            created_at: branch.created_at ?? '',
            description: branch.description ?? null,
            is_active: branch.is_active === true,
            size_bytes: branch.size_bytes ?? null
          }
        ]
      : []
  )
}
