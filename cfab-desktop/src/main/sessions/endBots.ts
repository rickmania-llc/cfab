// What an end would mean, and the end itself, for every kind of session.

import type { EndFacts, EndResult, SessionInfo } from '../../shared/ipc'
import type { SessionEndAnswer } from '../cli/sessionAnswers'
import type { BotRuns } from './botRuns'
import type { Processes } from './held/processes'
import type { SessionRecordFile } from './held/record'

export interface EndBotsDeps {
  app: { has(id: string): boolean; kill(id: string): Promise<void>; processOf(id: string): number | undefined }
  record: (id: string) => SessionRecordFile | undefined
  /** The record that names the bot's run; for one that the app holds, what its agent wrote under another ID. */
  recordOf: (id: string) => SessionRecordFile | undefined
  /** Reads every record again, because the watch may be a moment behind. */
  refresh: () => void
  processes: Processes
  runs: Pick<BotRuns, 'activeOf'>
  endSessions: (ids: string[]) => Promise<SessionEndAnswer[] | null>
  /** A held bot was ended from this app. */
  onEnded: (id: string) => void
}

const NOT_CONNECTED = 'It runs in a terminal outside this app and can only be ended there.'

export class EndBots {
  private readonly deps: EndBotsDeps

  constructor(deps: EndBotsDeps) {
    this.deps = deps
  }

  async facts(sessions: SessionInfo[]): Promise<EndFacts[]> {
    return Promise.all(sessions.map(async (session) => {
      const record = this.deps.record(session.id)
      const agent = record ? record.agent?.pid : this.deps.app.processOf(session.id)
      const { id, name, agentType, hold, look, need, canReopen } = session
      const written = this.deps.recordOf(session.id)
      const runs = written ? await this.deps.runs.activeOf(written) : []
      return {
        id, name, agentType, hold, look, need,
        runs: runs.map(({ run }) => ({
          id: run.run_id, phase: run.phase, isPaused: run.testing_pause !== null, done: run.requirements_completed, total: run.requirements_total
        })),
        programs: typeof agent === 'number' && look !== 'ended' ? this.deps.processes.programsBelow(agent) : [],
        isConversationKnown: canReopen && hold !== 'app'
      }
    }))
  }

  async end(given: string[]): Promise<EndResult[]> {
    const ids = [...new Set(given)]
    const isOwn = (id: string): boolean => this.deps.app.has(id)
    const own = ids.filter(isOwn)
    const isRunning = (id: string): boolean => {
      const record = this.deps.record(id)
      return record?.connection === 'held' && !record.ended
    }
    const held = ids.filter((id) => !isOwn(id) && isRunning(id))
    const reasons = new Map<string, string>()
    for (const id of ids) {
      const record = this.deps.record(id)
      if (!isOwn(id) && record && !record.ended && record.connection !== 'held') reasons.set(id, NOT_CONNECTED)
    }
    await Promise.all([this.endHeld(held, reasons), ...own.map((id) => this.endOwn(id, reasons))])
    for (const id of held) if (!reasons.has(id)) this.deps.onEnded(id)
    return ids.map((id) => ({ id, reason: reasons.get(id) ?? null }))
  }

  private async endOwn(id: string, reasons: Map<string, string>): Promise<void> {
    try {
      await this.deps.app.kill(id)
    } catch (error) {
      reasons.set(id, error instanceof Error ? error.message : String(error))
    }
  }

  /** The record decides: a bot can end by itself while the question is open, or after the call was cut off. */
  private async endHeld(ids: string[], reasons: Map<string, string>): Promise<void> {
    if (ids.length === 0) return
    const answers = await this.deps.endSessions(ids).catch(() => null)
    this.deps.refresh()
    for (const id of ids) {
      const answer = answers?.find((each) => each.id === id)
      const record = this.deps.record(id)
      if ((answer && answer.how !== 'failed') || !record || record.ended) continue
      reasons.set(id, answer?.reason ?? 'It still runs, and cfab sessions end did not say why.')
    }
  }
}
