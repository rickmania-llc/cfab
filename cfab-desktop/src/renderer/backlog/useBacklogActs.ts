import { useMemo } from 'react'
import { toastCliError } from '../components/shared'
import { capital, changeAtOnce, type RowChange } from '../../shared/backlog/backlogRows'
import { takeOutCall } from '../../shared/backlog/backlogText'
import { differentChanges, joinOf, type Pair } from '../../shared/backlog/sameProblem'
import * as planningStore from '../planning/planningStore'
import type { CliMutateArgsMap, CliMutateVerb, CliResult } from '../../shared/types/cli'
import { heldBacklog, holdBacklog, showOnTheWay } from './backlogStore'

export async function callCli<Verb extends CliMutateVerb>(verb: Verb, args: CliMutateArgsMap[Verb]): Promise<CliResult> {
  try {
    return await window.cfab.cli.mutate(verb, args)
  } catch (error) {
    return { ok: false, verb, message: error instanceof Error ? error.message : String(error) }
  }
}

/** Null when it was done, else the CLI's words for the dialog that asked. */
type Done = Promise<string | null>
interface Touched { item: string; updated_at: string | null }

export interface BacklogActs {
  change(row: Touched, change: Pick<RowChange, 'type' | 'impact'>): void
  close(items: string[], commit: string, note: string): Done
  dismiss(items: string[], reason: string): Done
  reopen(row: Touched, note?: string): void
  takeOut(item: string, from: { epic: string; feature: string }): void
  join(pair: Pair): Done
  different(pair: Pair): Done
  takeApart(item: string): void
}

/** The writes of a project's backlog. The watcher brings the new list; nothing here reads again. */
export function useBacklogActs(project: string): BacklogActs {
  return useMemo(() => {
    const did = (result: CliResult, said: string): string | null => {
      if (!result.ok) return result.message ?? 'The change was refused.'
      holdBacklog(project, { said })
      return null
    }
    const orToast = (refused: string | null): void => void (refused && toastCliError({ message: refused }))
    const atOnce = (row: Touched, change: RowChange, send: () => Promise<CliResult>, said: string): void => {
      void changeAtOnce((shown) => showOnTheWay(project, row.item, row.updated_at, shown), change, send).then((refused) => {
        orToast(refused)
        if (!refused) holdBacklog(project, { said })
      })
    }
    return {
      change: (row, change) => atOnce(
        row, change, () => callCli('backlogChange', { item: row.item, ...change }), `${row.item}: ${Object.entries(change).map(([key, value]) => `${key} ${capital(value)}`).join(', ')}`
      ),
      close: async (items, commit, note) => did(
        await callCli('backlogClose', { items, commit: commit.trim() || undefined, note: note.trim() || undefined }), `${items.join(', ')} closed as fixed`
      ),
      dismiss: async (items, reason) => {
        const refused = did(await callCli('backlogDismiss', { items, reason }), `${items.join(', ')} dismissed`)
        // The filter hides them now, so they would be a part of the next act without being seen.
        if (!refused) holdBacklog(project, { marks: heldBacklog(project).marks.filter((item) => !items.includes(item)) })
        return refused
      },
      reopen: (row, note) => atOnce(row, { state: 'open' }, () => callCli('backlogReopen', { items: [row.item], note }), `${row.item} is open again`),
      takeOut: async (item, { epic, feature }) => {
        const found = await planningStore.getFeature(epic, feature).catch(() => null)
        const name = found?.name ?? feature
        orToast(did(await callCli('backlogReopen', takeOutCall(item, name)), `${item} taken out of ${name}`))
      },
      join: async (pair) => {
        const { item, into } = joinOf(pair)
        return did(await callCli('backlogMerge', { item, into }), `${item} is now part of ${into}`)
      },
      different: async (pair) => {
        for (const change of differentChanges(pair)) {
          const refused = did(await callCli('backlogChange', change), 'Said to be different')
          if (refused) return refused
        }
        return null
      },
      takeApart: (item) => void callCli('backlogUnmerge', { item }).then((result) => orToast(did(result, `${item} is an item of its own again`)))
    }
  }, [project])
}
