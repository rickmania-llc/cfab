// The palette's actions. An action with a `verb` is gated on the CLI capability probe; one without (Resume,
// which opens a terminal) is always listed. Where a store module already wraps a verb, the action calls it;
// the branch verbs call `cli.mutate` directly because their hooks cannot run in this plain module.
import { updateEpicStatus, deleteEpic, updateFeatureStatus, getEpics, getEpic } from '../planning/planningStore'
import { createElement, type ReactNode } from 'react'
import { cancelRun, cleanupRun, getRuns } from '../factory/factoryApi'
import { CleanupConfirmBody } from '../factory/CleanupConfirmBody'
import type { ResumeSubject } from '../factory/useResumeInTerminal'
import { isCancellable, isResumable } from '../../shared/runStatus'
import { reviewStateLabel, reviewStateOf } from '../../shared/reviewState'
import type { CliMutateVerb } from '../../shared/types/cli'
import { unwrapCliResult } from '../cliError'

/** `hooks/useBranch.ts` only exposes React hooks (unusable from this plain data module) -- these four typed wrappers call `cli.mutate` directly, exactly what that hook's own body does, so the palette's branch actions still ride D:5's real typed argument shapes (never an `any`/`never` cast). */
async function switchBranch(name: string): Promise<void> {
  unwrapCliResult(await window.cfab.cli.mutate('branch switch', { name }), 'branch switch')
}
async function createBranch(name: string): Promise<void> {
  unwrapCliResult(await window.cfab.cli.mutate('branch create', { name }), 'branch create')
}
async function deleteBranch(name: string): Promise<void> {
  unwrapCliResult(await window.cfab.cli.mutate('branch delete', { name }), 'branch delete')
}
async function renameBranch(oldName: string, newName: string): Promise<void> {
  unwrapCliResult(await window.cfab.cli.mutate('branch rename', { oldName, newName }), 'branch rename')
}

export interface ActionListItem {
  id: string
  label: string
  hint?: string
}

export interface ActionRunContext {
  /** Pushes a chained list-picker (RD's "switch branch → the branch list") -- `items` are already resolved (this feature's targets -- branches/epics/features/runs -- are all small, already-read-through-`store.*`/`cli.listBranches` lists, never paginated). */
  pushListPicker: (opts: { title: string; items: readonly ActionListItem[]; onSelect: (id: string) => void }) => void
  /** Pushes a chained name-prompt (RD's "save-perspective → a name prompt", reused here for branch create/rename). */
  pushPrompt: (opts: { title: string; placeholder?: string; onSubmit: (value: string) => void }) => void
  /** Clears the whole chain -- called once a chain's terminal step fires. */
  clearPickers: () => void
  /** Non-destructive terminal step: runs immediately, toasts the outcome, closes the palette. */
  runDirect: (run: () => Promise<void>) => void
  /** Destructive terminal step (RD: "destructive rows render in destructive color and route through ConfirmDialog"): defers to the caller's ConfirmDialog, which itself calls `run` on confirm. */
  confirmAndRun: (opts: { title: string; message: ReactNode; confirmLabel?: string; run: () => Promise<void> }) => void
  /** Closes the palette, then asks to resume the run in a factory terminal; supplied by the palette because hooks own the launch modal. */
  resumeInTerminal: (run: ResumeSubject) => void
}

export interface ActionDefinition {
  id: string
  label: string
  /** The capability-map lookup key; an action with no CLI verb is always available. */
  verb?: CliMutateVerb
  destructive?: boolean
  run: (ctx: ActionRunContext) => void | Promise<void>
}

export const ACTION_REGISTRY: readonly ActionDefinition[] = [
  {
    id: 'switch-branch',
    label: 'Switch branch…',
    verb: 'branch switch',
    run: async (ctx) => {
      const branches = await window.cfab.cli.listBranches()
      ctx.pushListPicker({
        title: 'Switch to which branch?',
        items: branches.map((b) => ({ id: b.name, label: b.name, hint: b.is_active ? 'current' : undefined })),
        onSelect: (name) => {
          ctx.clearPickers()
          ctx.runDirect(() => switchBranch(name))
        }
      })
    }
  },
  {
    id: 'create-branch',
    label: 'Create branch…',
    verb: 'branch create',
    run: (ctx) => {
      ctx.pushPrompt({
        title: 'New branch name',
        placeholder: 'branch-name',
        onSubmit: (name) => {
          ctx.clearPickers()
          ctx.runDirect(() => createBranch(name))
        }
      })
    }
  },
  {
    id: 'delete-branch',
    label: 'Delete branch…',
    verb: 'branch delete',
    destructive: true,
    run: async (ctx) => {
      const branches = await window.cfab.cli.listBranches()
      ctx.pushListPicker({
        title: 'Delete which branch?',
        items: branches
          .filter((b) => !b.is_active)
          .map((b) => ({ id: b.name, label: b.name })),
        onSelect: (name) => {
          ctx.clearPickers()
          ctx.confirmAndRun({
            title: `Delete branch ${name}?`,
            message: 'This cannot be undone.',
            confirmLabel: 'Delete',
            run: () => deleteBranch(name)
          })
        }
      })
    }
  },
  {
    id: 'rename-branch',
    label: 'Rename branch…',
    verb: 'branch rename',
    run: async (ctx) => {
      const branches = await window.cfab.cli.listBranches()
      ctx.pushListPicker({
        title: 'Rename which branch?',
        items: branches.map((b) => ({ id: b.name, label: b.name })),
        onSelect: (oldName) => {
          ctx.pushPrompt({
            title: `Rename ${oldName} to…`,
            placeholder: 'new-branch-name',
            onSubmit: (newName) => {
              ctx.clearPickers()
              ctx.runDirect(() => renameBranch(oldName, newName))
            }
          })
        }
      })
    }
  },
  {
    id: 'archive-epic',
    label: 'Archive epic…',
    verb: 'archive-epic',
    destructive: true,
    run: async (ctx) => {
      const { epics } = await getEpics({ status: 'active' })
      ctx.pushListPicker({
        title: 'Archive which epic?',
        items: epics.map((e) => ({ id: e.slug, label: e.name })),
        onSelect: (slug) => {
          const epic = epics.find((e) => e.slug === slug)
          ctx.clearPickers()
          ctx.confirmAndRun({
            title: `Archive ${epic?.name ?? slug}?`,
            message: 'The epic moves to the archived filter until unarchived.',
            confirmLabel: 'Archive',
            run: () => updateEpicStatus(slug, 'archived')
          })
        }
      })
    }
  },
  {
    id: 'unarchive-epic',
    label: 'Unarchive epic…',
    verb: 'unarchive-epic',
    run: async (ctx) => {
      const { epics } = await getEpics({ status: 'archived' })
      ctx.pushListPicker({
        title: 'Unarchive which epic?',
        items: epics.map((e) => ({ id: e.slug, label: e.name })),
        onSelect: (slug) => {
          ctx.clearPickers()
          ctx.runDirect(() => updateEpicStatus(slug, 'active'))
        }
      })
    }
  },
  {
    id: 'delete-epic',
    label: 'Delete epic…',
    verb: 'delete-epic',
    destructive: true,
    run: async (ctx) => {
      const { epics } = await getEpics()
      ctx.pushListPicker({
        title: 'Delete which epic?',
        items: epics.map((e) => ({ id: e.slug, label: e.name })),
        onSelect: (slug) => {
          const epic = epics.find((e) => e.slug === slug)
          ctx.clearPickers()
          ctx.confirmAndRun({
            title: `Delete ${epic?.name ?? slug}?`,
            message: 'This cannot be undone. The store refuses if the epic still has quests or features.',
            confirmLabel: 'Delete',
            run: () => deleteEpic(slug)
          })
        }
      })
    }
  },
  {
    id: 'mark-executed',
    label: 'Mark feature executed…',
    verb: 'mark-executed',
    run: async (ctx) => {
      const { epics } = await getEpics()
      ctx.pushListPicker({
        title: 'Which epic?',
        items: epics.map((e) => ({ id: e.slug, label: e.name })),
        onSelect: async (epicSlug) => {
          const epic = await getEpic(epicSlug)
          const features = epic?.features ?? []
          ctx.pushListPicker({
            title: 'Which feature?',
            items: features.map((f) => ({ id: f.slug, label: f.name, hint: f.status })),
            onSelect: (featureSlug) => {
              ctx.clearPickers()
              ctx.runDirect(() => updateFeatureStatus(epicSlug, featureSlug, 'executed'))
            }
          })
        }
      })
    }
  },
  {
    id: 'cancel-run',
    label: 'Cancel factory run…',
    verb: 'run cancel',
    run: async (ctx) => {
      const runs = (await getRuns()).runs.filter(isCancellable)
      ctx.pushListPicker({
        title: 'Cancel which run?',
        items: runs.map((r) => ({ id: r.run_id, label: r.run_id, hint: r.status })),
        onSelect: (runId) => {
          ctx.clearPickers()
          ctx.runDirect(() => cancelRun(runId))
        }
      })
    }
  },
  {
    id: 'resume-run',
    label: 'Resume in terminal…',
    run: async (ctx) => {
      const { runs } = await getRuns()
      const resumable = runs.filter(isResumable)
      ctx.pushListPicker({
        title: 'Resume which run?',
        items: resumable.map((r) => ({ id: r.run_id, label: r.run_id, hint: r.status })),
        onSelect: (runId) => {
          const run = resumable.find((r) => r.run_id === runId)
          ctx.clearPickers()
          if (run) ctx.resumeInTerminal(run)
        }
      })
    }
  },
  {
    id: 'cleanup-run',
    label: 'Clean up factory run…',
    verb: 'run cleanup',
    destructive: true,
    run: async (ctx) => {
      const { runs } = await getRuns()
      const records = await Promise.all(runs.map((r) => window.cfab.store.getRunRecord(r.run_id).catch(() => null)))
      ctx.pushListPicker({
        title: 'Clean up which run?',
        items: runs.map((r, index) => ({
          id: r.run_id,
          label: r.run_id,
          hint: `${r.status} · ${reviewStateLabel(reviewStateOf(records[index]?.entry ?? null))}`
        })),
        onSelect: (runId) => {
          ctx.clearPickers()
          ctx.confirmAndRun({
            title: `Clean up ${runId}?`,
            message: createElement(CleanupConfirmBody, { run: runs.find((r) => r.run_id === runId) ?? { run_id: runId, status: 'unknown' } }),
            confirmLabel: 'Clean up',
            run: () => cleanupRun(runId)
          })
        }
      })
    }
  }
] as const

export function findAction(id: string): ActionDefinition | undefined {
  return ACTION_REGISTRY.find((action) => action.id === id)
}
