import assert from 'node:assert/strict'
import { mock } from 'node:test'
import type { IPty } from 'node-pty'
import { startedSessionEnvironment } from '../../src/main/cli/cliPath'
import { callEnvironment } from '../../src/main/cli/spawn'
import { SessionRegistry } from '../../src/main/sessions/SessionRegistry'
import { DEFAULT_SETTINGS, type AgentLaunchMetadata, type Settings } from '../../src/shared/ipc'
import { SECOND, T0 } from './fixtures'
import type { Definition } from './runner'

type Environment = Record<string, string | undefined>

const BARE = { executable: 'cfab', bundled: false }
const MARKS = { CFAB_SESSION_ID: 'a', CLAUDE_CODE_SESSION_ID: 'b', ANTIGRAVITY_CONVERSATION_ID: 'c', CFAB_SESSIONS_RECORD: 'off' }

/** A terminal in which nothing runs. */
export class StandInTerminal {
  readonly pid = 4242
  private give: (chunk: Buffer) => void = () => {}

  onData = (listener: (chunk: Buffer) => void): { dispose: () => void } => {
    this.give = listener
    return { dispose: () => {} }
  }

  private readonly ends = new Set<(event: { exitCode: number }) => void>()

  onExit = (listener: (event: { exitCode: number }) => void): { dispose: () => void } => {
    this.ends.add(listener)
    return { dispose: () => void this.ends.delete(listener) }
  }

  kill = (): void => {
    for (const listener of [...this.ends]) listener({ exitCode: 0 })
  }

  pause = (): void => {}
  resume = (): void => {}

  write(text: string): void {
    this.give(Buffer.from(text))
  }
}

export interface Started { file: string; args: string[]; env: Environment }

function registryOf(settings: Settings, onStart: (started: Started) => StandInTerminal): SessionRegistry {
  return new SessionRegistry({
    getSettings: async () => settings,
    startTerminal: (file, args, options) => onStart({ file, args: args as string[], env: options.env as Environment }) as unknown as IPty
  })
}

export function environmentChecks(): Definition[] {
  return [
    ['[R13-T1] a started session does not inherit the marks of the session the app was started from', () => {
      const env = startedSessionEnvironment(BARE, { ...MARKS, HOME: '/h' }, null)
      assert.deepEqual(Object.keys(env), ['HOME'])
    }],
    ['[R13-T2] nothing else is taken out of the environment', () => {
      const given = { HOME: '/h', LANG: 'C.UTF-8', CLAUDE_CONFIG_DIR: '/h/.cc', CFAB_SESSIONS: 'off' }
      const before = { ...given }
      assert.deepEqual(startedSessionEnvironment(BARE, given, null), before)
      const marked = { ...given, ...MARKS }
      startedSessionEnvironment(BARE, marked, '/w/other-store')
      assert.deepEqual(marked, { ...given, ...MARKS })
    }],
    ['[R13-T3] the store named in Settings is given to the session', () => {
      assert.equal(startedSessionEnvironment(BARE, {}, '/w/other-store').CFAB_DIR, '/w/other-store')
    }],
    ['[R13-T4] a store the app itself was started with is taken out when Settings names none', () => {
      assert.equal('CFAB_DIR' in startedSessionEnvironment(BARE, { CFAB_DIR: '/w/shell-store' }, null), false)
    }],
    ['[R13-T5] the bundled cfab still comes first in a session', () => {
      const cli = { executable: '/opt/app/cli/cfab', bundled: true }
      assert.equal(startedSessionEnvironment(cli, { PATH: '/usr/bin:/opt/app/cli' }, null).PATH, '/opt/app/cli:/usr/bin')
    }],
    ['[R13-T6] the two sides of the rule about recording hold together', () => {
      const env = { CFAB_SESSIONS_RECORD: 'off', HOME: '/h' }
      assert.equal(callEnvironment(env).CFAB_SESSIONS_RECORD, 'off')
      assert.equal('CFAB_SESSIONS_RECORD' in startedSessionEnvironment(BARE, env, null), false)
    }],
    ['[R13-T7] shells, Codex and a restarted agent all get that environment', async () => {
      const before = process.env.CFAB_SESSION_ID
      process.env.CFAB_SESSION_ID = 'the-session-of-the-app'
      try {
        const started: Started[] = []
        const registry = registryOf(DEFAULT_SETTINGS, (each) => {
          started.push(each)
          return new StandInTerminal()
        })
        const launchMetadata = { client: 'codex', requestId: 'r1', initialIntent: { kind: 'none' } } as unknown as AgentLaunchMetadata
        const agent = { agentType: 'planner' as const, cwd: '/w', executable: '/usr/bin/codex', argv: [], launchMetadata }
        await registry.spawn({ agentType: 'shell', cwd: '/w' })
        await registry.createAgentSession(agent)
        await registry.createAgentSession({ ...agent, launchMetadata: { ...launchMetadata, restartSourceSessionId: 'old' } })
        await registry.killAll()
        assert.equal(started.length, 3)
        assert.ok(started.every(({ env }) => env.PATH && !('CFAB_SESSION_ID' in env)))
      } finally {
        if (before === undefined) delete process.env.CFAB_SESSION_ID
        else process.env.CFAB_SESSION_ID = before
      }
    }],
    ['[R13-T8] the time of a shell\'s status moves only when its status changes', async () => {
      mock.timers.enable({ apis: ['Date', 'setInterval', 'setTimeout'], now: T0 })
      const pass = async (seconds: number): Promise<void> => {
        for (let second = 0; second < seconds; second += 1) {
          mock.timers.tick(SECOND)
          for (let turn = 0; turn < 10; turn += 1) await Promise.resolve()
        }
      }
      try {
        const terminal = new StandInTerminal()
        const settings = { ...DEFAULT_SETTINGS, waitingDetectionThresholds: { ...DEFAULT_SETTINGS.waitingDetectionThresholds, idleMs: 15 * SECOND, promptPatterns: [] } }
        const registry = registryOf(settings, () => terminal)
        await registry.spawn({ agentType: 'shell', cwd: '/w' })
        const seen = async (): Promise<unknown[]> => (await registry.list()).map(({ state, since }) => [state, since - T0])
        await pass(5)
        terminal.write('working')
        await pass(14)
        assert.deepEqual(await seen(), [['running', 0]])
        await pass(1)
        assert.deepEqual(await seen(), [['idle', 20 * SECOND]])
        await registry.killAll()
      } finally {
        mock.timers.reset()
      }
    }]
  ]
}
