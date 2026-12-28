import assert from 'node:assert/strict'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { AgentCapabilityService, CAPABILITY_LIMITS_MS, ClientRefusedError, runBoundedCommand, type AgentCapabilities, type AgentCapabilityRecord } from '../../src/main/agents/AgentCapabilityService'
import { CapabilityCache } from '../../src/main/agents/capabilityCache'
import { AgentLaunchCoordinator } from '../../src/main/sessions/AgentLaunchCoordinator'
import type { NonShellAgentType } from '../../src/shared/agentLaunch'
import { capabilityWords, factorySettingsNote } from '../../src/shared/agentLaunchForm'
import { DEFAULT_SETTINGS, type AgentClient, type SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import type { Definition } from './runner'

const HELP = '  --effort <level>  Effort level\n      (low, high)\n'
const FAST = '--bare --no-session-persistence -p --output-format json /model'
const OLD = '-p --output-format json /model'
const TIMED_OUT = new Error('Capability discovery timed out after 5 seconds')
const REFUSED = new ClientRefusedError('Capability probe exited 1')

const listOf = (...models: string[]): string =>
  JSON.stringify({ type: 'result', is_error: false, local_command: 'model', result: `Available: ${models.join(', ')}.` })

const aRecord = (client: AgentClient, version: string, discoveredAt: number, over: Partial<AgentCapabilityRecord> = {}): AgentCapabilityRecord => ({
  capabilityRef: `ref-${client}-${version}`, scopeKey: `scope-${client}-${version}`, client, executablePath: `/old/${client}`, version,
  contextGeneration: 'old', discoveredAt, source: client === 'agy' ? 'agy-cli-models' : 'claude-local-model', status: 'available',
  models: [{ id: `${client}-of-${version}`, label: 'made up', efforts: ['high'] }], ...over
})

type Answer = string | Error | ((signal?: AbortSignal) => Promise<string>)

/** The service with a made-up program in front of it, whose answers can be changed. */
class CapabilityLab {
  readonly root: string
  readonly cacheFile: string
  readonly asked: { argv: string; limit: number | undefined }[] = []
  readonly service: AgentCapabilityService
  version = '2.1.358'
  fast: Answer = listOf('opus', 'sonnet')
  old: Answer = listOf('old-opus')
  agyModels: Answer = 'gemini-4-neon-high   Gemini 4 Neon (High)\n'

  constructor(account: ThrowawayAccount, records: AgentCapabilityRecord[] | string = []) {
    this.root = mkdtempSync(join(account.root, 'cap'))
    this.cacheFile = join(this.root, 'cache.json')
    if (records.length > 0) writeFileSync(this.cacheFile, typeof records === 'string' ? records : JSON.stringify({ schemaVersion: 1, records }))
    for (const client of ['claude', 'agy']) this.program(client, 'exit 0')
    this.service = this.serviceWith(this.run)
  }

  serviceWith(runCommand?: typeof runBoundedCommand): AgentCapabilityService {
    return new AgentCapabilityService({ cache: new CapabilityCache(this.cacheFile), env: { PATH: `${this.root}:/usr/bin:/bin` }, runCommand })
  }

  program(name: string, text: string): void {
    writeFileSync(join(this.root, name), `#!/bin/sh\n${text}\n`)
    chmodSync(join(this.root, name), 0o700)
  }

  private readonly run: typeof runBoundedCommand = async (_program, argv, _cwd, _env, signal, limit) => {
    this.asked.push({ argv: argv.join(' '), limit })
    if (argv.includes('--version')) return { stdout: this.version, stderr: '' }
    if (argv.includes('--help')) return { stdout: HELP, stderr: '' }
    const answer = argv.includes('models') ? this.agyModels : argv.includes('--bare') ? this.fast : this.old
    if (answer instanceof Error) throw answer
    return { stdout: typeof answer === 'string' ? answer : await answer(signal), stderr: '' }
  }

  /** Everything it was run with but for its version and its help. */
  get questions(): string[] {
    return this.asked.map(({ argv }) => argv).filter((argv) => argv !== '--version' && argv !== '--help')
  }

  discover(over: Partial<Parameters<AgentCapabilityService['discover']>[0]> = {}, service = this.service): Promise<AgentCapabilities> {
    return service.discover({ client: 'claude', cwd: this.root, contextGeneration: 'now', ...over })
  }

  async until(isSo: () => boolean): Promise<void> {
    for (let turn = 0; turn < 400 && !isSo(); turn += 1) await new Promise((resolve) => setTimeout(resolve, 5))
    assert.ok(isSo(), 'it did not happen')
  }
}

const ids = ({ models }: AgentCapabilities): string[] => models.map(({ id }) => id)
/** Settles without failing, so that a check can look at it later. */
const outcomeOf = (answer: Promise<AgentCapabilities>): Promise<string> => answer.then(() => 'a list', (error: Error) => error.message)
const isGone = (pid: number): boolean => {
  try {
    process.kill(pid, 0)
    return false
  } catch {
    return true
  }
}

/** Starts a planner with the first model of what the service answers, and gives the arguments its command gets. */
async function started(lab: CapabilityLab): Promise<{ answer: AgentCapabilities; argv: readonly string[] | undefined; kind: string }> {
  let argv: readonly string[] | undefined
  const coordinator = new AgentLaunchCoordinator({
    settingsStore: { get: async () => structuredClone(DEFAULT_SETTINGS), set: async () => structuredClone(DEFAULT_SETTINGS) },
    capabilityService: lab.service,
    sessionRegistry: {
      list: async () => [],
      createAgentSession: async (input: { argv?: readonly string[] }) => {
        argv = input.argv
        return { id: 'made' } as SessionInfo
      },
      setLaunchDefaultsSave: () => undefined
    }
  })
  const { launchRequestId } = await coordinator.prepare(1, { flowId: 'flow', source: { kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd: lab.root } })
  const answer = await coordinator.capabilitiesFor(1, { scope: { kind: 'launchRequest', launchRequestId }, client: 'claude' }) as AgentCapabilities
  const [model] = answer.models
  const { kind } = await coordinator.commit(1, {
    launchRequestId, client: 'claude', capabilityRef: answer.capabilityRef, saveDefaults: false,
    choices: { model: { kind: 'explicit', value: model.id }, effort: { kind: 'explicit', value: 'high' } }
  })
  return { answer, argv, kind }
}

export function capabilityChecks(account: ThrowawayAccount): Definition[] {
  const saved = aRecord('claude', '2.1.278', 200)
  return [
    ['[R5-T1][F5-T1] the first question to Claude is the fast one', async () => {
      const lab = new CapabilityLab(account)
      const answer = await lab.discover()
      assert.deepEqual(lab.asked.map(({ argv }) => argv).sort(), ['--version', '--help', FAST].sort())
      assert.deepEqual(answer.models.map(({ id, efforts }) => [id, efforts]), [['opus', ['low', 'high']], ['sonnet', ['low', 'high']]])
      assert.equal(answer.version, '2.1.358')
      assert.equal('lastKnown' in answer, false)
    }],
    ['[R5-T2][F5-T2] the user\'s extra arguments come before the fast question', async () => {
      const lab = new CapabilityLab(account)
      await lab.discover({ claudeArgs: ['--verbose', '--dangerously-skip-permissions'] })
      assert.deepEqual(lab.questions, [`--verbose --dangerously-skip-permissions ${FAST}`])
    }],
    ['[R5-T3][F5-T3] extra arguments that already hold --bare do no harm', async () => {
      const lab = new CapabilityLab(account)
      lab.program('claude', `echo "$*" >> '${lab.root}/log'
case "$*" in
  --version) echo 2.1.358 ;;
  --help) echo '--effort <level> (low, high)' ;;
  *) echo '${listOf('opus')}' ;;
esac`)
      const answer = await lab.discover({ claudeArgs: ['--bare', '--no-session-persistence'] }, lab.serviceWith())
      assert.deepEqual(ids(answer), ['opus'])
      const questions = readFileSync(join(lab.root, 'log'), 'utf8').split('\n').filter((line) => line.includes('/model'))
      assert.deepEqual(questions, [`--bare --no-session-persistence ${FAST}`])
    }],
    ['[R5-T4][F5-T4] after a refusal the old question is asked once', async () => {
      const lab = new CapabilityLab(account)
      lab.program('claude', `echo "$*" >> '${lab.root}/log'
case "$*" in
  --version) echo 2.1.358 ;;
  --help) echo '--effort <level> (low, high)' ;;
  *--bare*) echo "error: unknown option '--bare'" >&2; exit 1 ;;
  *) echo '${listOf('old-opus')}' ;;
esac`)
      const answer = await lab.discover({}, lab.serviceWith())
      assert.deepEqual(ids(answer), ['old-opus'])
      assert.equal(answer.lastKnown, undefined)
      const asked = readFileSync(join(lab.root, 'log'), 'utf8').trim().split('\n')
      assert.deepEqual(asked.filter((line) => line.includes('/model')), [FAST, OLD])
      assert.equal(asked.filter((line) => line === '--help').length, 1)
    }],
    ['the answer of a client is read to its end, also when it leaves a program behind', async () => {
      const lab = new CapabilityLab(account)
      lab.program('claude', "sleep 2 &\necho 'the whole answer'")
      for (let turn = 0; turn < 5; turn += 1) {
        const { stdout } = await runBoundedCommand(join(lab.root, 'claude'), [], lab.root, { PATH: '/usr/bin:/bin' }, undefined, 1500)
        assert.equal(stdout, 'the whole answer\n')
      }
    }],
    ['[R5-T5][F5-T5] after a timeout the old question is not asked', async () => {
      const lab = new CapabilityLab(account)
      lab.fast = TIMED_OUT
      await assert.rejects(lab.discover(), /timed out/)
      assert.deepEqual(lab.questions, [FAST])
    }],
    ['[R5-T6][F5-T6] an answer that cannot be read does not lead to the old question', async () => {
      const lab = new CapabilityLab(account)
      lab.fast = 'not json'
      await assert.rejects(lab.discover())
      assert.deepEqual(lab.questions, [FAST])
    }],
    ['[R5-T7][F5-T7] a refusal of both questions is not tried a third time', async () => {
      const lab = new CapabilityLab(account)
      lab.fast = REFUSED
      lab.old = new ClientRefusedError('the second reason')
      await assert.rejects(lab.discover(), /the second reason/)
      assert.deepEqual(lab.questions, [FAST, OLD])
    }],
    ['[R5-T8][F5-T8] each question has its own limit', async () => {
      const lab = new CapabilityLab(account)
      lab.fast = REFUSED
      await lab.discover()
      assert.deepEqual(Object.fromEntries(lab.asked.map(({ argv, limit }) => [argv, limit])), { '--version': 5000, '--help': 5000, [FAST]: 5000, [OLD]: 15_000 })
      lab.asked.length = 0
      await lab.discover({ client: 'agy' })
      assert.deepEqual(lab.asked.map(({ limit }) => limit), [5000, 5000, 5000])
    }],
    ['[R5-T9][F5-T9] the limit for the whole question is 25 seconds', () => {
      assert.equal(new CapabilityLab(account).service.discoveryTimeoutMs, 25_000)
      const together = CAPABILITY_LIMITS_MS.fastQuestion + CAPABILITY_LIMITS_MS.oldQuestion
      assert.equal(together, 20_000)
      assert.ok(together < CAPABILITY_LIMITS_MS.discovery)
    }],
    ['[R5-T10][F5-T10] the message of a timeout names the limit that was used', async () => {
      const lab = new CapabilityLab(account)
      lab.program('claude', `echo $$ > '${lab.root}/pid'; exec sleep 60`)
      await assert.rejects(runBoundedCommand(join(lab.root, 'claude'), [], lab.root, { PATH: '/usr/bin:/bin' }, undefined, 1000), /timed out after 1 second$/)
      const pid = Number(readFileSync(join(lab.root, 'pid'), 'utf8'))
      await lab.until(() => isGone(pid))
    }],
    ['[R5-T11][F5-T11] a cancel ends the question that runs and gives no last list', async () => {
      for (const during of ['fast', 'old']) {
        const lab = new CapabilityLab(account, [saved])
        lab.program('claude', `echo "$*" >> '${lab.root}/log'
hang() { echo $$ > '${lab.root}/pid'; exec sleep 60; }
case "$*" in
  --version) echo 2.1.358 ;;
  --help) echo '--effort <level> (low, high)' ;;
  *--bare*) ${during === 'fast' ? 'hang' : 'exit 1'} ;;
  *) hang ;;
esac`)
        const cancel = new AbortController()
        const outcome = outcomeOf(lab.discover({ signal: cancel.signal }, lab.serviceWith()))
        await lab.until(() => existsSync(join(lab.root, 'pid')) && readFileSync(join(lab.root, 'pid'), 'utf8').endsWith('\n'))
        cancel.abort()
        assert.match(await outcome, /cancelled/)
        const pid = Number(readFileSync(join(lab.root, 'pid'), 'utf8'))
        await lab.until(() => isGone(pid))
        const questions = readFileSync(join(lab.root, 'log'), 'utf8').split('\n').filter((line) => line.includes('/model'))
        assert.deepEqual(questions, during === 'fast' ? [FAST] : [FAST, OLD])
      }
    }],
    ['[R5-T12][F5-T12] the last list of the same agent is given when none comes', async () => {
      const lab = new CapabilityLab(account, [saved, aRecord('agy', '1.6.3', 300), aRecord('claude', '2.1.269', 100)])
      lab.fast = TIMED_OUT
      const answer = await lab.discover()
      assert.deepEqual(ids(answer), ['claude-of-2.1.278'])
      assert.deepEqual(answer.lastKnown, { version: '2.1.278', why: 'Capability discovery timed out after 5 seconds' })
      lab.fast = new Error('\nfirst\nsecond')
      assert.equal((await lab.discover()).lastKnown?.why, 'first')
    }],
    ['[R5-T13][F5-T13] all other fields of such an answer describe the present program', async () => {
      const lab = new CapabilityLab(account, [saved])
      lab.fast = TIMED_OUT
      const { version, executablePath, contextGeneration, status, capabilityRef } = await lab.discover()
      assert.deepEqual([version, executablePath, contextGeneration, status], ['2.1.358', join(lab.root, 'claude'), 'now', 'available'])
      assert.notEqual(capabilityRef, saved.capabilityRef)
    }],
    ['[R5-T14][F5-T14] the last list is not written to the cache as a new one', async () => {
      const lab = new CapabilityLab(account, [saved])
      const before = readFileSync(lab.cacheFile, 'utf8')
      lab.fast = TIMED_OUT
      await lab.discover()
      assert.equal(readFileSync(lab.cacheFile, 'utf8'), before)
      lab.fast = listOf('opus')
      const next = await lab.discover()
      assert.deepEqual([ids(next), next.lastKnown], [['opus'], undefined])
      assert.equal(lab.questions.length, 2)
    }],
    ['[R5-T15][F5-T15] a refresh that fails gives the saved list with its reason', async () => {
      const lab = new CapabilityLab(account)
      await lab.discover()
      lab.fast = TIMED_OUT
      const again = await lab.discover({ refresh: true })
      assert.deepEqual(ids(again), ['opus', 'sonnet'])
      assert.equal(again.lastKnown?.version, '2.1.358')
      assert.equal((await lab.discover()).lastKnown, undefined)
    }],
    ['[R5-T16][F5-T16] without a record of the same agent the error is given', async () => {
      const lab = new CapabilityLab(account, [aRecord('agy', '1.6.3', 300)])
      lab.fast = TIMED_OUT
      await assert.rejects(lab.discover(), /timed out/)
    }],
    ['[R5-T17][F5-T17] without a path or a version there is no last list', async () => {
      const lab = new CapabilityLab(account, [saved])
      const empty = join(lab.root, 'empty')
      mkdirSync(empty)
      const without = new AgentCapabilityService({ cache: new CapabilityCache(lab.cacheFile), env: { PATH: empty } })
      await assert.rejects(lab.discover({}, without), /claude executable is unavailable/)
      lab.version = 'no number'
      await assert.rejects(lab.discover(), /exact semantic version/)
    }],
    ['[R5-T18][F5-T18] a damaged cache file counts as empty', async () => {
      const lab = new CapabilityLab(account, '{ broken')
      lab.fast = TIMED_OUT
      await assert.rejects(lab.discover(), /timed out after 5 seconds/)
    }],
    ['[R5-T19][F5-T19] every caller of one question gets the last list', async () => {
      const lab = new CapabilityLab(account, [saved])
      lab.fast = () => new Promise((_resolve, reject) => setTimeout(() => reject(TIMED_OUT), 50))
      const both = await Promise.all([lab.discover(), lab.discover()])
      assert.deepEqual(both.map(({ lastKnown }) => lastKnown?.version), ['2.1.278', '2.1.278'])
      assert.equal(lab.questions.length, 1)
    }],
    ['[R5-T20][F5-T20] the cancel of one caller does not take the last list from another', async () => {
      const lab = new CapabilityLab(account, [saved])
      let fail = (): void => {}
      lab.fast = () => new Promise((_resolve, reject) => { fail = () => reject(TIMED_OUT) })
      const cancel = new AbortController()
      const first = outcomeOf(lab.discover({ signal: cancel.signal }))
      const second = lab.discover()
      second.catch(() => {})
      await lab.until(() => lab.asked.filter(({ argv }) => argv === '--version').length === 2 && lab.questions.length === 1)
      await new Promise((resolve) => setTimeout(resolve, 20))
      cancel.abort()
      assert.match(await first, /cancelled/)
      fail()
      assert.equal((await second).lastKnown?.version, '2.1.278')
      assert.equal(lab.questions.length, 1)
    }],
    ['[R5-T21][F5-T21] the last list is there for the other agents too, whose questions stay as they are', async () => {
      const lab = new CapabilityLab(account, [aRecord('agy', '1.6.3', 300)])
      lab.version = '1.6.4'
      lab.agyModels = REFUSED
      const answer = await lab.discover({ client: 'agy' })
      assert.deepEqual([ids(answer), answer.lastKnown?.version], [['agy-of-1.6.3'], '1.6.3'])
      assert.deepEqual(lab.questions, ['models'])
      assert.equal(lab.asked.some(({ argv }) => argv.includes('--bare')), false)
    }],
    ['[R5-T22][F5-T22] looking for the latest record does not change which one is dropped', async () => {
      const others = Array.from({ length: 15 }, (_each, index) => aRecord('claude', `2.0.${index}`, index))
      const lab = new CapabilityLab(account, [saved, ...others])
      const cache = new CapabilityCache(lab.cacheFile)
      assert.equal((await cache.latestOf('claude'))?.version, '2.1.278')
      await cache.put(aRecord('claude', '2.1.358', 500))
      const { records } = JSON.parse(readFileSync(lab.cacheFile, 'utf8')) as { records: AgentCapabilityRecord[] }
      assert.deepEqual(records.map(({ version }) => version), [...others.map(({ version }) => version), '2.1.358'])
    }],
    ['[R5-T23][F5-T23] a start with a choice from the last list is accepted', async () => {
      const lab = new CapabilityLab(account, [{ ...saved, models: [{ id: 'opus', label: 'opus', efforts: ['high'] }] }])
      lab.fast = TIMED_OUT
      const { answer, argv, kind } = await started(lab)
      assert.equal(answer.lastKnown?.version, '2.1.278')
      assert.equal(kind, 'created')
      assert.deepEqual(argv, ['--model', 'opus', '--effort', 'high'])
    }],
    ['[R5-T24][F5-T24] the start of a bot never has the arguments of the question', async () => {
      const lab = new CapabilityLab(account)
      const { argv, kind } = await started(lab)
      assert.equal(kind, 'created')
      assert.deepEqual(lab.questions, [FAST])
      assert.deepEqual(argv, ['--model', 'opus', '--effort', 'high'])
    }],
    ['[R5-T25][F5-T25] the window says that it shows an older list', () => {
      assert.deepEqual(capabilityWords('claude', { lastKnown: { version: '2.1.278', why: 'it timed out' } }), {
        line: 'Claude Code did not say which models it has. This is the list of version 2.1.278.', why: 'it timed out', button: 'Try again'
      })
    }],
    ['[R5-T26][F5-T26] the button of the window follows what came', () => {
      assert.deepEqual(capabilityWords('claude', {}), { button: 'Refresh capabilities' })
      assert.deepEqual(capabilityWords('claude', undefined, 'claude executable is unavailable'), { line: 'claude executable is unavailable', button: 'Try again' })
    }],
    ['[R5-T27][F5-T27] only a factory bot gets the line about the factory\'s settings', () => {
      const kinds: NonShellAgentType[] = ['planner', 'knowledge', 'factory', 'review']
      assert.deepEqual(kinds.map(factorySettingsNote), [
        undefined, undefined,
        'This is for the bot\'s own session. The factory\'s agents take their effort, and a model where one is set, from the factory\'s settings.',
        undefined
      ])
    }]
  ]
}
