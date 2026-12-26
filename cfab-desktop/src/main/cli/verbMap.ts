// The normative verb map + capability probe (RD d5-cli-invoker R5, part 1 --
// data + probe). Binds every frozen `[MUT]` hook (ui-port-inventory grail)
// to a concrete `cfab` verb, states its per-verb D:1 dependency, and
// implements the `UNKNOWN_VERB`/`unavailable` graceful-degradation probe.
// This resolves ui-port Open Question 6. Pure data/logic over the typed
// results (envelope.ts) -- no IPC wiring here (that's step 7,
// `cliHandlers.ts`).
//
// IMPORTANT: the RD's own table conceptually names verbs in a two-word
// `epic archive <slug>` style. The REAL installed binary's argv (verified
// empirically against the installed `cfab` binary -- `cfab --help` and
// per-verb `--help`) uses different concrete tokens for several entries
// (e.g. `archive-epic <slug>`, not `epic archive <slug>`). This module's
// `verb` field keeps the RD's conceptual/display name (so the map reads
// against the RD's own table); `argvBase` carries the REAL argv tokens the
// installed binary actually resolves. The "Ships today?" column is
// authoring-time expectation ONLY -- `probeCapabilities()` (the live
// `--help` probe against the installed binary) is the runtime source of
// truth; verb presence is NEVER hard-coded.
//
// Capability probing never causes a side effect: Click resolves (or
// rejects, via `GatewayGroup.resolve_command`) a command name before
// `--help` is even parsed, so `<verbTokens> --help` is a safe, read-only
// way to ask "is this verb registered?" without invoking it -- exit 3 +
// `error.code:'UNKNOWN_VERB'` means unregistered; anything else (normally
// exit 0 + Click's help text) means it is present.

import { spawnCfab } from './spawn'
import { parseCliOutput } from './envelope'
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
  /** The `[MUT]` hook (ui-port frozen surface) or read hook this entry backs -- documentation only. */
  hook: string
  /** RD-conceptual display verb name -- matches `CliMutateVerb`'s literal union for mutate entries, or a descriptive read-verb name otherwise. */
  verb: string
  /** REAL argv tokens for the installed binary (probe base; mutate entries append their own args on top in `buildMutateArgv`). */
  argvBase: readonly string[]
  kind: 'mutate' | 'read'
  /** Authoring-time D:1 dependency note (RD R5) -- never the runtime source of truth. */
  d1Dependency: string
}

/**
 * The normative verb map (RD R5's "coordination artifact between D:5
 * (caller) and D:1 (builder)"), reproducing the RD's table verbatim in
 * data form, cross-checked argv-token-for-token against the installed
 * binary.
 */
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
  }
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
  'import apply'
])

/** Mutate verbs whose success is a `data` envelope rather than `post_cascade`. */
export const DATA_RESULT_VERBS: ReadonlySet<CliMutateVerb> = new Set<CliMutateVerb>(['export', 'import preview'])

/** Builds the real argv tokens for a `cli.mutate` verb from its typed args, never a shell string; the base tokens come from `VERB_MAP`. */
export function buildMutateArgv<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): string[] {
  switch (verb) {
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
      // The config body is written to stdin (`buildMutateStdin`) via
      // `--config-file -`, the CLI's documented stdin convention -- never
      // interpolated into argv (typed-args-only, R1).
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
      // Exhaustiveness guard: a new CliMutateVerb added to cli.ts without a
      // matching case here is a build-time error, never a silent runtime gap.
      const exhaustive: never = verb
      throw new Error(`buildMutateArgv: unhandled verb ${String(exhaustive)}`)
    }
  }
}

/** Returns the stdin body for verbs that take their payload via stdin (`testconfig set --config-file -`, `import --decisions -`), else `undefined`. */
export function buildMutateStdin<V extends CliMutateVerb>(verb: V, args: CliMutateArgsMap[V]): string | undefined {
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
 * The per-call environment for verbs that need one: the import verbs pass the bundle password here and
 * nowhere else. An `undefined` value deletes the key, so a password inherited from the launching shell
 * can never reach an import that was not given one.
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

// ---------------------------------------------------------------------
// Capability probe (RD R5) -- side-effect-free `--help` probing.
// ---------------------------------------------------------------------

/**
 * Probes whether `argvTokens` names a verb registered on the installed
 * gateway, WITHOUT causing any side effect: `<argvTokens> --help` is
 * resolved by Click's command-resolution step before any argument/option
 * parsing happens, so an unregistered (sub)command still short-circuits to
 * the `UNKNOWN_VERB` envelope (stdout, exit 3) exactly as a real invocation
 * would, while a registered command just prints its (non-JSON) help text
 * and exits 0 -- never actually running the mutation.
 */
export async function probeVerb(argvTokens: readonly string[], cfabDir?: string): Promise<boolean> {
  const raw = await spawnCfab([...argvTokens, '--help'], { cfabDir })
  if (raw.exitCode === 3) {
    const parsed = parseCliOutput(raw.stdout, argvTokens.join(' '))
    if (parsed.kind === 'error' && parsed.code === 'UNKNOWN_VERB') return false
  }
  return true
}

/**
 * Probes every mapped verb concurrently (all read-only `--help` calls) and
 * returns the full capability map (RD R5) -- `cli.capabilities()`'s
 * backing implementation. Never hard-codes presence; a verb's `available`
 * flag is always this call's live result against the installed binary.
 */
export async function probeCapabilities(cfabDir?: string): Promise<VerbCapabilityMap> {
  const map: VerbCapabilityMap = {}
  await Promise.all(
    VERB_MAP.map(async (entry) => {
      const available = await probeVerb(entry.argvBase, cfabDir)
      map[entry.verb] = { hook: entry.hook, verb: entry.verb, d1Dependency: entry.d1Dependency, available }
    })
  )
  return map
}

// ---------------------------------------------------------------------
// cli.listBranches() backing implementation (RD R5)
// ---------------------------------------------------------------------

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
