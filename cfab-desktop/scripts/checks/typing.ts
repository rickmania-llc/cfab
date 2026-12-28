import assert from 'node:assert/strict'
import { mock } from 'node:test'
import type { WebContents } from 'electron'
import type { IPty } from 'node-pty'
import { SessionRegistry } from '../../src/main/sessions/SessionRegistry'
import { SessionStateDetector } from '../../src/main/sessions/stateDetect'
import { DEFAULT_SETTINGS, type SessionInfo, type SessionState } from '../../src/shared/ipc'
import { T0 } from './fixtures'
import type { Definition } from './runner'

const PROMPT = 'sam@host:~$ '
const PAGE = { id: 1, isDestroyed: () => false, send: () => {}, on: () => {}, once: () => {}, off: () => {}, removeListener: () => {} } as unknown as WebContents
const IDLE = ['idle', undefined]
const waitsFor = (words: string): unknown[] => ['waiting-for-input', words]

/** Lets *ms* pass in steps shorter than the detector's own, with the answers of its settings in between. */
async function pass(ms: number): Promise<void> {
  for (let left = ms; left > 0; left -= 50) {
    mock.timers.tick(Math.min(50, left))
    for (let turn = 0; turn < 10; turn += 1) await Promise.resolve()
  }
}

/** A session of the app with a terminal that is moved by hand. */
class Shell {
  readonly told: [SessionState, string | undefined][] = []
  /** What the terminal prints within the call that writes to it. */
  echo: string | null = null
  private give: (chunk: Buffer) => void = () => {}
  private end: (event: { exitCode: number }) => void = () => {}
  private readonly registry: SessionRegistry
  private id = ''

  private constructor() {
    const terminal = {
      onData: (listener: (chunk: Buffer) => void) => { this.give = listener; return { dispose: () => {} } },
      onExit: (listener: (event: { exitCode: number }) => void) => { this.end = listener; return { dispose: () => {} } },
      write: () => { if (this.echo !== null) this.say(this.echo) },
      kill: () => this.end({ exitCode: 0 }),
      pause: () => {}, resume: () => {}, resize: () => {}
    }
    this.registry = new SessionRegistry({
      getSettings: async () => DEFAULT_SETTINGS,
      startTerminal: () => terminal as unknown as IPty,
      onSessionState: (_session, state, meta) => void this.told.push([state, meta?.promptExcerpt])
    })
  }

  static async start(agentType: SessionInfo['agentType'] = 'shell'): Promise<Shell> {
    const shell = new Shell()
    const agent = { agentType: 'planner' as const, cwd: '/w', executable: '/usr/bin/claude', argv: [], launchMetadata: undefined }
    const { id } = agentType === 'shell'
      ? await shell.registry.spawn({ agentType, cwd: '/w' })
      : await shell.registry.createAgentSession(agent as unknown as Parameters<SessionRegistry['createAgentSession']>[0])
    shell.id = id
    shell.registry.attachView(id, PAGE, 'interactive')
    return shell
  }

  say(text: string): void {
    this.give(Buffer.from(text))
  }

  type(text: string): void {
    this.registry.write(this.id, PAGE, text)
  }

  /** The state once nothing more comes, and its words. */
  async settles(): Promise<unknown[]> {
    await pass(1000)
    return this.told.at(-1) ?? []
  }

  get everWaited(): boolean {
    return this.told.some(([state]) => state === 'waiting-for-input')
  }

  close(): Promise<void> {
    return this.registry.killAll()
  }
}

type Check = (open: (agentType?: SessionInfo['agentType']) => Promise<Shell>) => Promise<void>

/** Runs *check* with made-up time; each session it opens is quiet at a prompt. */
function timed(check: Check): () => Promise<void> {
  return async () => {
    mock.timers.enable({ apis: ['Date', 'setInterval', 'setTimeout'], now: T0 })
    const shells: Shell[] = []
    try {
      await check(async (agentType) => {
        const shell = await Shell.start(agentType)
        shells.push(shell)
        shell.say(PROMPT)
        assert.deepEqual(await shell.settles(), IDLE)
        return shell
      })
    } finally {
      for (const shell of shells) await shell.close()
      mock.timers.reset()
    }
  }
}

/** What a session does with *output* that comes *after* so long. */
async function judged(shell: Shell, typed: string, after: number, output: string): Promise<unknown[]> {
  shell.type(typed)
  await pass(after)
  shell.say(output)
  return shell.settles()
}

export function typingChecks(): Definition[] {
  return [
    ['[R3-T1][F3-T1] Tab with several matches raises no need', timed(async (open) => {
      const shell = await open()
      shell.told.length = 0
      shell.type('ls /etc/s')
      assert.deepEqual(await judged(shell, '\t', 50, `\x07\r\nsecurity  shadow\r\n${PROMPT}ls /etc/s`), IDLE)
      assert.deepEqual(shell.told.map(([state]) => state), ['running', 'idle'])
    })],
    ['[R3-T2][F3-T2] a typed text that ends with a colon raises no need', timed(async (open) => {
      const shell = await open()
      for (const key of 'echo foo:') {
        shell.type(key)
        await pass(50)
        shell.say(key)
      }
      await pass(10_000)
      assert.deepEqual(shell.told.at(-1), IDLE)
      assert.equal(shell.everWaited, false)
    })],
    ['[R3-T3][F3-T3] a password question after Enter waits', timed(async (open) => {
      const shell = await open()
      assert.deepEqual(await judged(shell, 'sudo ls\r', 50, 'sudo ls\r\n[sudo] password for sam: '), waitsFor('[sudo] password for sam:'))
    })],
    ['[R3-T4][F3-T4] a question of a command after Enter waits', timed(async (open) => {
      const shell = await open()
      assert.deepEqual(await judged(shell, 'read -p "Continue? "\r', 50, '\r\nContinue? '), waitsFor('Continue?'))
    })],
    ['[R3-T5][F3-T5] a question that comes long after one key waits', timed(async (open) => {
      assert.deepEqual(await judged(await open(), 'x', 5000, 'Proceed? (y/n)'), waitsFor('Proceed? (y/n)'))
    })],
    ['[R3-T6][F3-T6] an answer that is typed and not yet sent raises no need', timed(async (open) => {
      const shell = await open()
      shell.say('\r\nOverwrite? (y/n)')
      assert.deepEqual(await shell.settles(), waitsFor('Overwrite? (y/n)'))
      shell.told.length = 0
      await judged(shell, 'y', 50, 'y')
      await pass(5000)
      assert.deepEqual(shell.told.map(([state]) => state), ['running', 'idle'])
    })],
    ['[R3-T7][F3-T7] the question from before the typing does not come back', timed(async (open) => {
      const shell = await open()
      shell.say('\r\nOverwrite? (y/n)')
      await shell.settles()
      await judged(shell, 'y', 50, 'y')
      await pass(2000)
      shell.say('\x1b[?25h')
      assert.deepEqual(await shell.settles(), IDLE)
    })],
    ['[R3-T8][F3-T8] output 1.9 seconds after unfinished typing is still the echo', timed(async (open) => {
      assert.deepEqual(await judged(await open(), 'a', 1900, '\x07\r\nName:'), IDLE)
    })],
    ['[R3-T9][F3-T9] output 2.1 seconds after unfinished typing is judged as ever', timed(async (open) => {
      assert.deepEqual(await judged(await open(), 'a', 2100, '\x07\r\nName:'), waitsFor('Name:'))
    })],
    ['[R3-T10][F3-T10] Enter after unfinished typing makes it sent', timed(async (open) => {
      const shell = await open()
      shell.type('sudo')
      shell.say('sudo')
      await pass(100)
      assert.deepEqual(await judged(shell, ' ls\r', 0, '\r\n[sudo] password for sam: '), waitsFor('[sudo] password for sam:'))
    })],
    ['[R3-T11][F3-T11] the control keys that end an input count as sent', timed(async (open) => {
      for (const key of ['\x03', '\x04', '\x1a']) {
        const shell = await open()
        shell.type('abc')
        assert.deepEqual(await judged(shell, key, 50, '\x07\r\nReally stop? (y/n)'), waitsFor('Really stop? (y/n)'), JSON.stringify(key))
      }
    })],
    ['[R3-T12][F3-T12] the last key of one write decides', timed(async (open) => {
      assert.equal((await judged(await open(), 'ls\r', 50, '\x07'))[0], 'waiting-for-input')
      assert.deepEqual(await judged(await open(), '\rls', 50, '\x07'), IDLE)
    })],
    ['[R3-T13][F3-T13] a paste that ends with a line end is sent and one that does not is unfinished', timed(async (open) => {
      assert.equal((await judged(await open(), '\x1b[200~echo hi\n\x1b[201~', 50, '\x07'))[0], 'waiting-for-input')
      assert.deepEqual(await judged(await open(), '\x1b[200~echo hi\x1b[201~', 50, '\x07'), IDLE)
    })],
    ['[R3-T14][F3-T14] a lone Escape and an arrow key are unfinished typing', timed(async (open) => {
      for (const key of ['\x1b', '\x1b[A']) assert.deepEqual(await judged(await open(), key, 100, '\x07'), IDLE, JSON.stringify(key))
    })],
    ['[R3-T15][F3-T15] reports of the terminal do not count as typing', timed(async (open) => {
      for (const report of ['\x1b[I', '\x1b[<35;5;5M', '\x1b[?62;22;52c', '\x1b[10;1R', '\x1b[0n']) {
        assert.deepEqual(await judged(await open(), report, 100, '\x07\r\ndone'), waitsFor('done'), JSON.stringify(report))
      }
    })],
    ['a question of a command that asks for the place of the cursor waits', timed(async (open) => {
      const shell = await open()
      shell.type('gh auth login\r')
      shell.say('\r\n\x1b[6n')
      shell.type('\x1b[9;1R')
      shell.say('? Continue? (Y/n)\x1b[6n')
      shell.type('\x1b[9;19R')
      await pass(50)
      shell.say('\x1b[?25h')
      assert.deepEqual(await shell.settles(), waitsFor('? Continue? (Y/n)'))
    })],
    ['[R3-T16][F3-T16] typing changes nothing for an agent', timed(async (open) => {
      assert.deepEqual(await judged(await open('planner'), 'y', 100, '\r\nApprove? (y/n)'), waitsFor('Approve? (y/n)'))
    })],
    ['[R3-T17][F3-T17] the typing is known before the shell can echo it', timed(async (open) => {
      const shell = await open()
      shell.echo = '\x07'
      shell.type('\t')
      assert.deepEqual(await shell.settles(), IDLE)
      assert.equal(shell.everWaited, false)
    })],
    ['[R3-T18][F3-T18] a shell that is restored begins without typing', timed(async (open) => {
      const before = await open()
      before.type('a')
      await before.close()
      const restored = await Shell.start()
      await pass(100)
      restored.say('\x07done')
      assert.deepEqual(await restored.settles(), waitsFor('done'))
      await restored.close()
    })],
    ['[R3-T19][F3-T19] typing into a shell that has exited does nothing', async () => {
      const told: unknown[] = []
      const detector = new SessionStateDetector({
        isShell: true,
        getThresholds: async () => DEFAULT_SETTINGS.waitingDetectionThresholds,
        onTransition: (state, meta) => void told.push([state, meta])
      })
      detector.markExited(0)
      detector.typed('ls')
      await Promise.resolve()
      assert.deepEqual(told, [['exited', { exitCode: 0 }]])
    }],
    ['[R3-T20][F3-T20] what was typed is not among the words of a need', timed(async (open) => {
      const shell = await open()
      shell.type('hunter2')
      shell.say('hunter2')
      await pass(3000)
      shell.say('\x07')
      await shell.settles()
      assert.ok(shell.everWaited)
      assert.equal(JSON.stringify(shell.told).includes('hunter2'), false)
    })]
  ]
}
