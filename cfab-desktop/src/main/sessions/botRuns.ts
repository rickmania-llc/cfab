// Which factory runs go on in a bot, by the rules of the runtime's `ending.py`.

import type { BotRun } from '../../shared/ipc'
import { isPaused, isResumable } from '../../shared/runStatus'
import { placeInRun } from '../../shared/bots/steps'
import { runSteps } from '../../shared/runSteps'
import type { FactoryRunSummary, RunStateSnapshot } from '../../shared/types/factory'
import { textOf, timeOf, type SessionRecordFile } from './held/record'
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

/** The run records no word of its own for a failure; these say what stood in its way. */
function reasonOf(run: RunStateSnapshot): string | null {
  if (run.testing_pause) return run.testing_pause.reason
  if (run.status !== 'failed') return null
  return run.test_status_reason ?? (run.test_contract?.status === 'unavailable' ? run.test_contract.reason : null)
}

/** One that ended before the bot was last started belongs to an earlier part of its life. */
function isSince(run: Pick<FactoryRunSummary, 'status' | 'completed_at' | 'started_at'>, record: SessionRecordFile): boolean {
  return run.status === 'running' || timeOf(run.completed_at ?? run.started_at) >= timeOf(record.started_at)
}

const byStart = (one: ActiveRun, other: ActiveRun): number => other.run.started_at.localeCompare(one.run.started_at)

export class BotRuns {
  private readonly deps: BotRunsDeps

  constructor(deps: BotRunsDeps) {
    this.deps = deps
  }

  /** The run a screen shows for the bot: one that goes on, first the one it was sent for, else the one that began last. */
  async shownOf(record: SessionRecordFile): Promise<BotRun | undefined> {
    const all = await this.of(record, (summary) => isSince(summary, record))
    const [last] = all.sort(byStart)
    const active = all.filter(({ run }) => run.status === 'running')
    const shown = active.find(({ id }) => id === record.link?.run_id) ?? active[0] ?? last
    if (!shown) return undefined
    const { run } = shown
    return {
      id: run.run_id,
      paused: isPaused(run),
      done: run.requirements_completed,
      total: run.requirements_total,
      steps: runSteps(run).map(({ key, tone, note }) => ({ key, tone, note })),
      status: run.status,
      reason: reasonOf(run),
      pause: run.testing_pause && { step: run.testing_pause.step, check: run.testing_pause.check },
      canResume: isResumable(run),
      pausedAt: run.testing_pause?.paused_at ?? null,
      epic: run.epic_slug,
      feature: run.feature_slug,
      at: run.status === 'running' ? placeInRun(run) : null
    }
  }

  /** A paused run is active too: its state still says that it runs. */
  async activeOf(record: SessionRecordFile): Promise<ActiveRun[]> {
    return this.of(record, ({ status }) => status === 'running')
  }

  private async of(record: SessionRecordFile, counts: (run: FactoryRunSummary) => boolean): Promise<ActiveRun[]> {
    const own = await this.deps.store()
    const linked = textOf(record.link?.store)
    const found = new Map<string, ActiveRun>()
    for (const store of linked && !isSameStore(own, linked) ? [own, linked] : [own]) {
      const { runs } = await this.deps.runs(store)
      for (const summary of runs) {
        const id = summary.run_id
        if (!counts(summary) || found.has(id)) continue
        if (id !== record.link?.run_id && !isFrom(record, summary)) continue
        const run = await this.deps.run(store, id)
        if (run) found.set(id, { id, store, run })
      }
    }
    return [...found.values()]
  }
}
