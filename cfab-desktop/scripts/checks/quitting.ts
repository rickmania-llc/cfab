import assert from 'node:assert/strict'
import { quitPlan, Quitting, type QuittingDeps } from '../../src/main/quitPlan'
import { quitWords } from '../../src/shared/bots/botText'
import type { QuitRequestedPayload, SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { HandClock, settled, wait } from './doubles'
import { aBot, SECOND } from './fixtures'
import { HandWindow } from './madeUpHelper'
import type { Definition } from './runner'
import { withStarts, type StartLab } from './startLab'
import { openView } from './viewLab'

const TWO = ['1111111111111111', '2222222222222222']
const held = (count: number): SessionInfo[] => Array.from({ length: count }, (_, index) => aBot({ id: `held-${index}`, look: index % 2 ? 'working' : 'resting' }))
const shell = aBot({ id: 'shell', agentType: 'shell', job: null, client: undefined, hold: 'app', name: 'storefront', cwd: '/w/storefront', look: 'resting' })
const codex = aBot({ id: 'codex', client: 'codex', hold: 'app', name: 'planner: cart-sync' })
const BODY = 'They are here when you open the app again. In a terminal, type cfab sessions.'
const noticeOf = (sessions: SessionInfo[]): unknown => {
  const plan = quitPlan(sessions)
  return plan.kind === 'go' ? plan.notice : 'asked'
}
const questionOf = (sessions: SessionInfo[]): QuitRequestedPayload => {
  const plan = quitPlan(sessions)
  if (plan.kind !== 'ask') throw new Error('nothing is asked')
  return plan.question
}

type Role = 'workbench' | 'wall'

/** An app with windows that closes them when it quits, as Electron does. */
class MadeUpApp {
  readonly roles: Set<Role>
  popOuts = 1
  isGone = false
  goneAt: number | null = null
  readonly questions: { to: Role; question: QuitRequestedPayload }[] = []
  readonly notices: string[] = []
  readonly ended: string[] = []
  readonly clock: HandClock
  readonly quitting: Quitting

  constructor(sessions: SessionInfo[], over: Partial<QuittingDeps> & { clock?: HandClock } = {}, roles: Role[] = ['workbench']) {
    this.roles = new Set(roles)
    this.clock = over.clock ?? new HandClock()
    this.quitting = new Quitting({
      sessions: async () => sessions,
      startsDecided: async () => {},
      ask: (question) => {
        const [to] = this.roles
        if (to) this.questions.push({ to, question })
        return to !== undefined
      },
      notify: async ({ title }) => void this.notices.push(title),
      endOwn: async () => void this.ended.push(...sessions.filter(({ hold }) => hold === 'app').map(({ id }) => id)),
      quit: () => this.quit(),
      ...over,
      clock: this.clock
    })
  }

  quit(): void {
    if (this.quitting.quitAsked()) return
    for (const role of [...this.roles]) this.close(role)
    if (this.roles.size > 0) return
    this.isGone = true
    this.goneAt ??= this.clock.now()
  }

  close(role: Role): void {
    if (this.quitting.windowCloses(this.roles.size === 1)) return
    this.roles.delete(role)
    if (this.roles.size === 0) this.popOuts = 0
    if (this.roles.size === 0 && !this.isGone) this.isGone = true
  }
}

async function noRejection(check: () => Promise<void>): Promise<void> {
  const unhandled: unknown[] = []
  const note = (reason: unknown): void => void unhandled.push(reason)
  process.on('unhandledRejection', note)
  try {
    await check()
    await wait()
  } finally {
    process.off('unhandledRejection', note)
  }
  assert.deepEqual(unhandled, [])
}

/** The real way of starting bots, and an app that quits over it. */
function quittingOver(start: StartLab): MadeUpApp {
  return new MadeUpApp([], {
    clock: start.lab.clock,
    sessions: () => start.lab.directory.list(),
    startsDecided: () => start.lab.directory.startsDecided(),
    endOwn: () => start.lab.directory.killAll()
  })
}

export function quittingChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R9-T1] with nothing running the app closes at once', async () => {
      assert.deepEqual(quitPlan([]), { kind: 'go', notice: null })
      const app = new MadeUpApp([])
      app.quit()
      await settled()
      assert.deepEqual([app.isGone, app.questions, app.notices], [true, [], []])
    }],
    ['[R9-T2] with only held bots nothing is asked and a notice says that they stay', () => {
      assert.deepEqual(noticeOf(held(6)), { title: 'CFAB is closed. 6 bots keep running.', body: BODY })
    }],
    ['[R9-T3] what ends with the app is asked about by name', () => {
      const question = questionOf([shell, codex, ...held(6)])
      assert.deepEqual(question.ending.map(({ name, what }) => [name, what]), [['storefront', 'plain shell'], ['planner: cart-sync', 'Codex']])
      assert.deepEqual(quitWords(question), { lead: 'Two things end with the app:', staying: 'Your other 6 bots keep running.', button: 'Quit and end 2' })
    }],
    ['[R9-T4] one thing and no held bot have their own words', () => {
      const question = questionOf([aBot({ hold: 'app', client: 'claude' })])
      assert.deepEqual(question.ending.map(({ what }) => what), ['Claude Code'])
      assert.deepEqual(quitWords(question), { lead: 'One thing ends with the app:', staying: null, button: 'Quit and end 1' })
    }],
    ['[R9-T5] a single bot that stays is said in the singular', () => {
      assert.deepEqual(noticeOf(held(1)), { title: 'CFAB is closed. 1 bot keeps running.', body: BODY })
      assert.equal(quitWords(questionOf([shell, ...held(1)])).staying, 'Your other bot keeps running.')
    }],
    ['[R9-T6] shells that have exited and bots that are not connected are not counted', () => {
      const away = [1, 2, 3].map((id) => aBot({ id: `away-${id}`, hold: 'none', look: 'not-connected' }))
      assert.deepEqual(noticeOf([{ ...shell, state: 'exited', look: 'ended' }, ...held(2), ...away]), { title: 'CFAB is closed. 2 bots keep running.', body: BODY })
    }],
    ['[R9-T7] closing the last window asks the same question and holds the window back', async () => {
      const app = new MadeUpApp([shell])
      app.close('workbench')
      await settled()
      assert.deepEqual([[...app.roles], app.questions.map(({ to }) => to), app.popOuts, app.isGone], [['workbench'], ['workbench'], 1, false])
    }],
    ['[R9-T8] closing one of two role windows asks nothing', async () => {
      const app = new MadeUpApp([shell], {}, ['workbench', 'wall'])
      app.close('workbench')
      await settled()
      assert.deepEqual([[...app.roles], app.questions.length], [['wall'], 0])
      app.close('wall')
      await settled()
      assert.deepEqual([[...app.roles], app.questions.map(({ to }) => to)], [['wall'], ['wall']])
    }],
    ['[R9-T9] after the answer the app ends what it holds and asks no second time', async () => {
      const app = new MadeUpApp([shell, codex])
      app.quit()
      await settled()
      await app.quitting.confirmed()
      assert.deepEqual([app.ended, app.isGone, app.questions.length], [['shell', 'codex'], true, 1])
    }],
    ['[R9-T10] after a cancel the next quit asks again', async () => {
      const app = new MadeUpApp([shell])
      for (const count of [1, 2]) {
        app.quit()
        await settled()
        assert.equal(app.questions.length, count)
        app.quitting.cancelled()
      }
      assert.deepEqual([app.ended, app.isGone], [[], false])
    }],
    ['[R9-T11] quitting and closing the last window at once ask one question', async () => {
      const app = new MadeUpApp([shell])
      app.quit()
      app.close('workbench')
      await settled()
      app.close('workbench')
      await settled()
      assert.deepEqual([app.questions.length, app.roles.size], [1, 1])
    }],
    ['[R9-T12] held bots are never ended by quitting', () => {
      const calls: string[][] = []
      const endSessions = async (ids: string[]): Promise<null> => {
        calls.push(ids)
        return null
      }
      return withStarts(account, { lab: { endSessions } }, async (start) => {
        await start.start()
        start.record('3333333333333333', start.terminal.pid)
        await start.lab.clock.advance(SECOND)
        const window = new HandWindow()
        const views = [await openView(start.lab, { id: TWO[0], key: 'a', window }), await openView(start.lab, { id: TWO[1], key: 'b', window })]
        await start.lab.directory.spawn({ agentType: 'shell', cwd: start.lab.root })
        const app = quittingOver(start)
        app.quit()
        await settled()
        assert.deepEqual(app.questions.map(({ question }) => [question.ending.length, question.staying]), [[1, 3]])
        await app.quitting.confirmed()
        assert.equal(app.isGone, true)
        window.destroy()
        await settled()
        for (const { side } of views) assert.deepEqual([side.messages('leave').length, side.messages('end').length], [1, 0])
        assert.deepEqual([calls, start.terminals.map(({ signals }) => signals.length > 0)], [[], [false, true]])
      })
    }],
    ['[R9-T13] the notice is shown whatever the notification setting says', async () => {
      // The setting is no part of what the quit is given, so it cannot keep the notice back.
      const app = new MadeUpApp(held(2))
      app.quit()
      await settled()
      assert.deepEqual([app.notices, app.isGone], [['CFAB is closed. 2 bots keep running.'], true])
    }],
    ['[R9-T14] a notice that never appears holds the app for at most one second', async () => {
      const app = new MadeUpApp(held(2), { notify: () => new Promise(() => {}) })
      const askedAt = app.clock.now()
      app.quit()
      await app.clock.advance(SECOND - 1)
      assert.equal(app.isGone, false)
      await app.clock.advance(1)
      assert.deepEqual([app.isGone, app.goneAt], [true, askedAt + SECOND])
    }],
    ['[R9-T15] when a question was asked there is no notice', async () => {
      const app = new MadeUpApp([shell, ...held(2)])
      app.quit()
      await settled()
      await app.quitting.confirmed()
      assert.deepEqual([app.questions.length, app.notices, app.isGone], [1, [], true])
    }],
    ['[R9-T16] a start that is not decided is waited for, two seconds at most', async () => {
      await withStarts(account, {}, async (start) => {
        await start.start()
        const app = quittingOver(start)
        app.quit()
        await start.lab.clock.advance(0.9 * SECOND)
        assert.equal(app.isGone, false)
        start.record(TWO[0], start.terminal.pid)
        await start.lab.clock.advance(0.2 * SECOND)
        await wait()
        assert.deepEqual([app.isGone, app.questions, app.notices], [true, [], ['CFAB is closed. 1 bot keeps running.']])
      })
      await withStarts(account, {}, async (start) => {
        await start.start()
        const app = quittingOver(start)
        const askedAt = start.lab.clock.now()
        app.quit()
        await start.lab.clock.advance(1.9 * SECOND)
        assert.equal(app.isGone, false)
        await start.lab.clock.advance(0.1 * SECOND)
        await wait()
        assert.deepEqual([app.isGone, app.goneAt], [true, askedAt + 2 * SECOND])
        await start.lab.clock.advance(30 * SECOND)
      })
    }],
    ['[R9-T17] something that cannot be ended does not keep the app open', () => noRejection(async () => {
      const app = new MadeUpApp([shell], { endOwn: async () => { throw new Error('It did not end') } })
      app.quit()
      await settled()
      await app.quitting.confirmed()
      assert.deepEqual([app.questions.length, app.isGone], [1, true])
    })]
  ]
}
