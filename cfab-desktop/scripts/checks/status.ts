import assert from 'node:assert/strict'
import { botStatus, nextStatusChange, type KnownOfBot, type StatusFacts } from '../../src/shared/bots/botStatus'
import { UNEXPECTED_FOR_MS } from '../../src/shared/sessionLimits'
import { canRest } from '../../src/shared/bots/botText'
import { countBots } from '../../src/shared/bots/crew'
import type { BotJob } from '../../src/shared/ipc'
import { aBot, DAY, facts, HOUR, MINUTE, SECOND, stamp, T0 } from './fixtures'
import type { Definition } from './runner'

const ALL_JOBS: (BotJob | null)[] = ['planner', 'knowledge', 'index', 'factory', 'review', null]

/** Look and need of a bot, some time after its stop. */
function seenAs(over: Partial<StatusFacts>, after = HOUR, known: KnownOfBot = {}): [string, string | null] {
  const { look, need } = botStatus(facts(over), known, T0 + after)
  return [look, need]
}

function ended(cause: string, how: 'ended' | 'unexpected' = 'unexpected'): Partial<StatusFacts> {
  return { state: 'ended', ended: { at: stamp(T0), how, cause } }
}

export function statusChecks(): Definition[] {
  return [
    ['[R2-T37] row 1: a bot that ended unexpectedly within seven days and was not dismissed needs the user', () => {
      assert.deepEqual(botStatus(facts(ended('crash')), {}, T0 + DAY), { look: 'stopped', need: 'stopped-unexpectedly', since: T0 })
    }],
    ['[R2-T38] row 1: the limit is seven days, the last moment included', () => {
      assert.deepEqual(seenAs(ended('helper_gone'), 7 * DAY), ['stopped', 'stopped-unexpectedly'])
      assert.deepEqual(seenAs(ended('helper_gone'), 7 * DAY + SECOND), ['ended', null])
    }],
    ['[R2-T39] row 1: only the end that was dismissed is taken away', () => {
      assert.deepEqual(seenAs(ended('crash'), HOUR, { dismissed: '2026-12-26T10:00:00Z' }), ['ended', null])
      assert.deepEqual(seenAs(ended('crash'), HOUR, { dismissed: '2026-12-20T10:00:00Z' }), ['stopped', 'stopped-unexpectedly'])
    }],
    ['[R2-T40] row 1: a bot that is only gone never counts as stopped unexpectedly', () => {
      assert.deepEqual(seenAs(ended('gone')), ['ended', null])
    }],
    ['[R2-T41] row 1 wins over row 3', () => {
      assert.deepEqual(seenAs({ ...ended('computer_stopped'), hold: 'none' }), ['stopped', 'stopped-unexpectedly'])
    }],
    ['[R2-T42] row 2: a bot that ended normally is ended', () => {
      assert.deepEqual(botStatus(facts(ended('exit', 'ended')), {}, T0 + 5 * MINUTE), { look: 'ended', need: null, since: T0 })
    }],
    ['[R2-T43] row 3 wins over row 4: a not connected bot never needs the user', () => {
      assert.deepEqual(seenAs({ hold: 'none', state: 'waiting', kind: 'permission' }), ['not-connected', null])
    }],
    ['[R2-T44] row 4: a waiting bot needs the user for the kind it reports', () => {
      const kinds = ['permission', 'question', 'auth', null] as const
      assert.deepEqual(kinds.map((kind) => seenAs({ state: 'waiting', kind })),
        [['waiting', 'permission'], ['waiting', 'question'], ['waiting', 'auth'], ['waiting', 'question']])
    }],
    ['[R2-T45] row 5: a working bot needs nobody', () => {
      assert.deepEqual(botStatus(facts({ state: 'working' }), {}, T0 + HOUR), { look: 'working', need: null, since: T0 })
    }],
    ['[R2-T46] row 6: a guessed stop needs the user from 15 seconds on', () => {
      assert.deepEqual(seenAs({ job: 'factory', source: 'screen' }, 14_999), ['resting', null])
      assert.deepEqual(seenAs({ job: 'factory', source: 'screen' }, 15_000), ['waiting', 'quiet'])
    }],
    ['[R2-T47] row 6: a guess counts for every job and for none', () => {
      for (const job of ALL_JOBS) assert.deepEqual(seenAs({ job, source: 'screen' }, MINUTE), ['waiting', 'quiet'], String(job))
    }],
    ['[R2-T48] row 7: a planner or reviewer that reported its stop needs the user at once', () => {
      for (const job of ['planner', 'review'] as const) {
        assert.deepEqual(seenAs({ job, startedAt: T0 - 10 * MINUTE }, SECOND), ['waiting', 'stopped-turn'])
      }
    }],
    ['[R2-T49] row 7: a stop within the first 30 seconds counts only when the app saw the bot work', () => {
      const early = { startedAt: T0, since: stamp(T0 + 30 * SECOND) }
      assert.deepEqual(seenAs(early, 5 * MINUTE), ['resting', null])
      assert.deepEqual(seenAs(early, 5 * MINUTE, { worked: true }), ['waiting', 'stopped-turn'])
      assert.deepEqual(seenAs({ startedAt: T0, since: stamp(T0 + 31 * SECOND) }, 5 * MINUTE), ['waiting', 'stopped-turn'])
    }],
    ['[R2-T50] row 7: the app\'s own guess waits 15 seconds', () => {
      const guessed = { hold: 'app', source: 'app' } as const
      assert.deepEqual(seenAs(guessed, 14_999, { worked: true }), ['resting', null])
      assert.deepEqual(seenAs(guessed, 15_000, { worked: true }), ['waiting', 'stopped-turn'])
    }],
    ['[R2-T51] rows 6 and 7: a stop that was seen is finished, and the next stop needs the user again', () => {
      const known = { seen: '2026-12-26T10:00:00Z' }
      assert.deepEqual(seenAs({}, HOUR, known), ['finished', null])
      assert.deepEqual(seenAs({ since: '2026-12-26T10:20:00Z' }, HOUR, known), ['waiting', 'stopped-turn'])
      assert.deepEqual(seenAs({ source: 'screen' }, HOUR, known), ['finished', null])
    }],
    ['[R2-T52] row 8: jobs that work alone are finished as soon as they stop', () => {
      for (const job of ['factory', 'knowledge', 'index', null] as const) assert.deepEqual(seenAs({ job }), ['finished', null], String(job))
    }],
    ['only the user puts a finished bot to rest, and its next turn is finished anew', () => {
      const known = { rested: '2026-12-26T10:00:00Z' }
      assert.deepEqual(seenAs({ job: 'factory' }, 30 * DAY), ['finished', null])
      assert.deepEqual(seenAs({ job: 'factory' }, HOUR, known), ['resting', null])
      assert.deepEqual(seenAs({ job: 'factory', since: '2026-12-26T10:20:00Z' }, HOUR, known), ['finished', null])
    }],
    ['a bot that has done nothing yet is not finished, and a short turn that the app saw is', () => {
      const fresh = { job: 'factory', startedAt: T0 - 5 * SECOND } as const
      assert.deepEqual([seenAs(fresh)[0], seenAs(fresh, HOUR, { worked: true })[0]], ['resting', 'finished'])
    }],
    ['bots that stopped before the app knew finished ones stay at rest', () => {
      const looks = [T0, T0 - SECOND].map((restedUntil) => seenAs({ job: 'factory' }, HOUR, { restedUntil })[0])
      assert.deepEqual(looks, ['resting', 'finished'])
    }],
    ['a shell is never finished', () => {
      assert.deepEqual(seenAs({ job: null, isShell: true, hold: 'app', source: 'app' }, SECOND, { seen: '2026-12-26T10:00:00Z' }), ['resting', null])
    }],
    ['[R2-T53] idle with the source none is no stop', () => {
      assert.deepEqual(seenAs({ source: 'none' }), ['resting', null])
    }],
    ['[R2-T54] the counts leave out shells and bots that ended', () => {
      const crew = [
        ...Array.from({ length: 5 }, () => aBot({ look: 'working' })),
        aBot({ look: 'stopped', need: 'stopped-unexpectedly' }),
        aBot({ look: 'waiting', need: 'question' }),
        aBot({ look: 'ended' }),
        aBot({ agentType: 'shell', job: null })
      ]
      assert.deepEqual(countBots(crew), { bots: 7, needYou: 2 })
    }],
    ['the next change by time alone is the end of the 15 seconds or of the seven days', () => {
      assert.equal(nextStatusChange(facts({ source: 'screen' }), {}, T0 + SECOND), T0 + 15 * SECOND)
      assert.equal(nextStatusChange(facts({ source: 'screen' }), {}, T0 + 15 * SECOND), null)
      assert.equal(nextStatusChange(facts({}), {}, T0), null)
      assert.equal(nextStatusChange(facts({ source: 'screen' }), { seen: stamp(T0) }, T0), null)
      assert.equal(nextStatusChange(facts(ended('crash')), {}, T0 + DAY), T0 + UNEXPECTED_FOR_MS + 1)
      assert.equal(nextStatusChange(facts(ended('exit', 'ended')), {}, T0 + DAY), null)
    }],
    ['[R7-T1] a paused run is a need whatever its bot\'s status is', () => {
      for (const over of [{ state: 'idle' }, { state: 'waiting', kind: 'question' }, { state: 'waiting', kind: 'permission' }] as const) {
        assert.deepEqual(seenAs({ job: 'factory', ...over }, SECOND, { run: 'paused' }), ['waiting', 'run-paused'])
      }
    }],
    ['[R7-T2] the bot of a paused run that works needs nobody', () => {
      assert.deepEqual(seenAs({ job: 'factory', state: 'working' }, SECOND, { run: 'paused' }), ['working', null])
      assert.deepEqual(seenAs({ job: 'factory' }, SECOND, { run: 'paused', hasHelpers: true }), ['working', null])
    }],
    ['[R7-T3] the need ends when the pause is over', () => {
      assert.deepEqual(seenAs({ job: 'factory', state: 'working' }, SECOND, { run: 'running' }), ['working', null])
    }],
    ['[R7-T4] a factory bot that stops before its run is finished needs the user', () => {
      assert.deepEqual(seenAs({ job: 'factory' }, SECOND, { run: 'running' }), ['waiting', 'run-stopped'])
    }],
    ['[R7-T5] such a stop is none while helper agents run', () => {
      assert.deepEqual(seenAs({ job: 'factory' }, SECOND, { run: 'running', hasHelpers: true }), ['working', null])
    }],
    ['[R7-T6] a factory bot without a run is finished at once', () => {
      assert.deepEqual(seenAs({ job: 'factory' }, 0), ['finished', null])
    }],
    ['[R7-T7] a stop before the end that was seen is finished, and the next one counts again', () => {
      const known = { run: 'running', seen: '2026-12-26T10:00:00Z' } as const
      assert.deepEqual(seenAs({ job: 'factory' }, SECOND, known), ['finished', null])
      assert.deepEqual(seenAs({ job: 'factory', since: '2026-12-26T10:20:00Z' }, HOUR, known), ['waiting', 'run-stopped'])
      assert.equal(canRest('run-stopped'), true)
    }],
    ['[R7-T8] a failure needs the user until it is put away, and not while something else goes on', () => {
      const known = { failure: 'run r1' }
      assert.deepEqual(seenAs({ job: 'factory' }, SECOND, known), ['waiting', 'run-failed'])
      assert.deepEqual(seenAs({ job: 'factory' }, SECOND, { ...known, dismissed: 'run r1' }), ['finished', null])
      assert.deepEqual(seenAs({ job: 'factory' }, SECOND, { ...known, dismissed: 'run r0' }), ['waiting', 'run-failed'])
      assert.deepEqual(seenAs({ job: 'factory', state: 'working' }, SECOND, known), ['working', null])
      assert.deepEqual(seenAs({ job: 'factory', state: 'waiting', kind: 'permission' }, SECOND, known), ['waiting', 'permission'])
    }],
    ['an agent that the app held and that exited has ended, never stopped', () => {
      assert.deepEqual(seenAs({ ...ended('crash'), hold: 'app' }), ['ended', null])
    }]
  ]
}
