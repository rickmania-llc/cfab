// Which factory runs go on in a bot, by the rules of the runtime's `ending.py`.

import type { FactoryRunSummary, RunStateSnapshot } from '../../shared/types/factory'
import { textOf, type SessionRecordFile } from './held/record'
import { isSameStore } from './held/places'

export interface BotRunsDeps {
  /** The app's store as it is configured. */
  store: () => Promise<string>
  runs: (store: string) => Promise<{ runs: FactoryRunSummary[] }>
  /** The whole run: only that counts the finished requirements. */
  run: (store: string, id: string) => Promise<RunStateSnapshot | null>
}

export interface ActiveRun {
  id: string
  store: string
  run: RunStateSnapshot
}

/** The run's own word counts before its conversation: another session may go on with that. */
function isFrom(record: SessionRecordFile, { session }: FactoryRunSummary): boolean {
  if (!session) return false
  if (session.id) return session.id === record.id
  const { conversation } = record
  return session.agent === record.agent?.name && session.conversation_id !== null &&
    [conversation?.id, ...(conversation?.earlier ?? [])].includes(session.conversation_id)
}

export class BotRuns {
  private readonly deps: BotRunsDeps

  constructor(deps: BotRunsDeps) {
    this.deps = deps
  }

  /** A paused run is active too: its state still says that it runs. */
  async activeOf(record: SessionRecordFile): Promise<ActiveRun[]> {
    const own = await this.deps.store()
    const linked = textOf(record.link?.store)
    const found = new Map<string, ActiveRun>()
    for (const store of linked && !isSameStore(own, linked) ? [own, linked] : [own]) {
      const { runs } = await this.deps.runs(store)
      for (const summary of runs) {
        const id = summary.run_id
        if (summary.status !== 'running' || found.has(id)) continue
        if (id !== record.link?.run_id && !isFrom(record, summary)) continue
        const run = await this.deps.run(store, id)
        if (run) found.set(id, { id, store, run })
      }
    }
    return [...found.values()]
  }
}
