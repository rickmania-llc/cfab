import assert from 'node:assert/strict'
import { CliInvoker, type CliInvokerDeps } from '../../src/main/cli/CliInvoker'
import type { SpawnResult } from '../../src/main/cli/spawn'
import { SessionSetupService } from '../../src/main/sessions/SessionSetupService'
import { lineQuestion, SessionSwitch, switchTable, type SwitchRow } from '../../src/shared/bots/sessionSwitch'
import type { SessionSetup, StartupLineState } from '../../src/shared/ipc'
import { wait } from './doubles'
import type { Definition } from './runner'

const HOME = '/h'
const LINES = ['# >>> cfab sessions >>>', '[ -r "/h/s/shell.sh" ] && . "/h/s/shell.sh"', '# <<< cfab sessions <<<']
const KEYS = ['ctrl+\\', 'ctrl+]', 'f5', 'none']
const ONLY_HERE = 'Only in this app. Sessions started in a terminal end with it.'

function setup(helper: 'on' | 'off', line: StartupLineState, over: Partial<SessionSetup> = {}): SessionSetup {
  const hasFile = line !== 'no_line_for_shell'
  return {
    helper, isSetUp: true, reason: null, leaveKey: 'ctrl+\\', leaveKeys: KEYS,
    startupLine: { state: line, file: hasFile ? '~/.bashrc' : null, lines: hasFile ? LINES : null }, ...over
  }
}

const rowsOf = (state: SessionSetup, held = 0): Record<string, string> =>
  Object.fromEntries(switchTable(state, held).rows.map(({ name, text }: SwitchRow) => [name, text]))

interface Call { argv: string[]; dir: string | null }

interface Account { helper: 'on' | 'off'; line: StartupLineState; isSetUp: boolean; leaveKey: string }

/** A `cfab` with accounts made up of a few words, and the app's side of the section up to the switch. */
class SettingsLab {
  readonly calls: Call[] = []
  readonly account: Account = { helper: 'off', line: 'missing', isSetUp: true, leaveKey: 'ctrl+\\' }
  /** What the store named in Settings answers, when one is named. */
  named: Account | null = null
  /** Runs in place of what a change does. */
  change: ((argv: string[]) => SpawnResult | Promise<SpawnResult>) | null = null
  garbage: string | null = null
  readonly cli: CliInvoker
  readonly section: SessionSwitch

  constructor() {
    const spawn = (async (argv: string[], options?: { cfabDir?: string }) => {
      this.calls.push({ argv, dir: options?.cfabDir ?? null })
      const isRead = argv.join(' ') === 'sessions config --json'
      return isRead ? this.read(options?.cfabDir ?? null) : this.change ? this.change(argv) : this.does(argv)
    }) as CliInvokerDeps['spawn']
    this.cli = new CliInvoker({ getCfabDir: async () => (this.named ? '/w/other' : '/h/.cfab'), spawn })
    this.section = new SessionSwitch(new SessionSetupService({ cli: this.cli, namedStore: async () => (this.named ? '/w/other' : null), home: HOME }))
  }

  get changes(): string[] {
    return this.calls.map(({ argv }) => argv.join(' ')).filter((line) => line !== 'sessions config --json')
  }

  get reads(): number {
    return this.calls.length - this.changes.length
  }

  get table(): ReturnType<typeof switchTable> {
    return switchTable(this.section.view.setup, 0)
  }

  private answer(verb: string, more: Record<string, unknown>): SpawnResult {
    return { exitCode: 0, stderr: '', stdout: JSON.stringify({ ok: true, verb, post_cascade: { statuses: {}, files_touched: [], ...more } }) }
  }

  private read(dir: string | null): SpawnResult {
    if (this.garbage !== null) return { exitCode: 0, stderr: '', stdout: this.garbage }
    const { helper, line, isSetUp, leaveKey } = dir === '/w/other' && this.named ? this.named : this.account
    return this.answer('sessions config', {
      leave_key: leaveKey, leave_keys: KEYS, helper, set_up: isSetUp, reason: isSetUp ? null : 'the session helper is not set up in this account',
      startup_line: { state: line, shell: 'bash', file: `${HOME}/.bashrc`, lines: LINES }
    })
  }

  does(argv: string[]): SpawnResult {
    if (argv[1] === 'on') Object.assign(this.account, { helper: 'on', line: 'present' })
    if (argv[1] === 'off') this.account.helper = 'off'
    if (argv[1] === 'config') this.account.leaveKey = argv[3]
    return this.answer(`sessions ${argv[1]}`, { startup_line: 'present', warnings: [] })
  }
}

async function aSection(over: Partial<Account> = {}): Promise<SettingsLab> {
  const lab = new SettingsLab()
  Object.assign(lab.account, over)
  await lab.section.load()
  return lab
}

/** Runs a change while another write is in the queue: it has to wait for it. */
async function waitsInTheQueue(lab: SettingsLab, change: () => Promise<void>, line: string): Promise<void> {
  let finish: () => void = () => {}
  const queued = lab.change
  lab.change = (argv) => (argv[0] === 'config' ? new Promise((resolve) => { finish = () => resolve({ exitCode: 0, stdout: '', stderr: '' }) }) : (queued ?? ((each: string[]) => lab.does(each)))(argv))
  const write = lab.cli.configSetRoots(['/w'])
  await wait()
  const running = change()
  await wait()
  assert.ok(!lab.changes.includes(line))
  finish()
  await Promise.all([write, running])
  assert.equal(lab.changes.filter((each) => each === line).length, 1)
}

const tableChecks: Definition[] = [
  ['[R16-T12] turned on and complete', () => {
    const state = setup('on', 'present')
    assert.equal(switchTable(state, 6).isOn, true)
    assert.deepEqual(rowsOf(state, 6), {
      Now: 'On. 6 sessions are running.', 'Start-up line': 'In ~/.bashrc',
      'Open terminals': 'A terminal that was open before you turned this on has to be opened again.'
    })
  }],
  ['[R16-T13] turned off with sessions still running', () => {
    const state = setup('off', 'present')
    assert.equal(switchTable(state, 6).isOn, false)
    assert.deepEqual(rowsOf(state, 6), {
      Now: 'Off. New sessions end with their window.',
      'Still running': '6 sessions that were already going. They stay until you end them.',
      'Start-up line': 'Stays in ~/.bashrc and does nothing while this is off.'
    })
  }],
  ['[R16-T14] turned off without a line and without sessions there is only the first row', () => {
    assert.deepEqual(rowsOf(setup('off', 'missing')), { Now: 'Off. New sessions end with their window.' })
  }],
  ['[R16-T15] turned on without its line is not fully set up', () => {
    const [missing, changed] = [setup('on', 'missing'), setup('on', 'changed')]
    for (const state of [missing, changed]) {
      assert.equal(switchTable(state, 6).isOn, false)
      assert.equal(rowsOf(state, 6).Now, ONLY_HERE)
    }
    assert.equal(rowsOf(missing).Missing, 'The start-up line in ~/.bashrc')
    assert.match(rowsOf(changed).Missing, /start-up line in ~\/\.bashrc.*changed/)
  }],
  ['[R16-T16] a damaged line and a shell without one have their own rows', () => {
    const damaged = setup('on', 'damaged')
    assert.equal(rowsOf(damaged).Now, ONLY_HERE)
    assert.match(rowsOf(damaged)['Start-up line'], /marker/)
    const without = setup('on', 'no_line_for_shell')
    assert.equal(switchTable(without, 6).isOn, true)
    assert.equal(rowsOf(without).Now, 'On, in this app.')
    assert.equal(rowsOf(without)['Start-up line'], 'There is none for this shell, only for bash and zsh, so terminals start sessions directly.')
  }],
  ['[R16-T17] an account that is not set up has a switch that cannot be moved', () => {
    const state = setup('on', 'missing', { isSetUp: false, reason: 'run.py is missing' })
    assert.match(rowsOf(state).Now, /^Not set up\. .*run\.py is missing/)
    assert.equal(switchTable(state, 0).canMove, false)
  }],
  ['[R16-T18] turning on asks first when the line is not right', async () => {
    const titles = { missing: 'Add these lines to ~/.bashrc?', changed: 'Put these lines right in ~/.bashrc?' }
    for (const line of ['missing', 'changed'] as const) {
      const lab = await aSection({ line })
      await lab.section.move()
      assert.deepEqual(lab.section.view.question, { title: titles[line], file: '~/.bashrc', lines: LINES })
      assert.deepEqual(lab.changes, [])
    }
    assert.equal(lineQuestion(setup('off', 'present')), null)
    assert.equal(lineQuestion(setup('off', 'no_line_for_shell')), null)
  }]
]

const actionChecks: Definition[] = [
  ['[R16-T19] after a yes, or without a question, the app turns sessions on', async () => {
    for (const line of ['missing', 'present'] as const) {
      const lab = await aSection({ line })
      const reads = lab.reads
      await waitsInTheQueue(lab, async () => {
        await lab.section.move()
        if (line === 'missing') await lab.section.answer(true)
      }, 'sessions on --yes --json')
      assert.ok(lab.reads > reads)
      assert.equal(lab.table.isOn, true)
      assert.equal(lab.section.view.question, null)
    }
  }],
  ['[R16-T20] not now runs nothing', async () => {
    const lab = await aSection()
    const rows = lab.table
    await lab.section.move()
    assert.ok(lab.section.view.question)
    await lab.section.answer(false)
    assert.deepEqual(lab.changes, [])
    assert.equal(lab.section.view.question, null)
    assert.deepEqual(lab.table, rows)
  }],
  ['[R16-T21] turning off asks nothing', async () => {
    const lab = await aSection({ helper: 'on', line: 'present' })
    const reads = lab.reads
    await waitsInTheQueue(lab, () => lab.section.move(), 'sessions off --json')
    assert.ok(lab.reads > reads)
    assert.equal(lab.table.isOn, false)
  }],
  ['[R16-T22] while a command runs the switch cannot be moved', async () => {
    const lab = await aSection({ line: 'present' })
    let finish: () => void = () => {}
    lab.change = (argv) => new Promise((resolve) => { finish = () => resolve(lab.does(argv)) })
    const first = lab.section.move()
    await wait()
    assert.equal(lab.section.view.isBusy, true)
    await lab.section.move()
    finish()
    await first
    assert.deepEqual(lab.changes, ['sessions on --yes --json'])
    assert.equal(lab.section.view.isBusy, false)
  }],
  ['[R16-T23] a command that fails or times out shows its reason and the real state', async () => {
    const reason = 'the setup record could not be written'
    const failing = await aSection({ line: 'present' })
    failing.change = () => ({ exitCode: 1, stderr: '', stdout: JSON.stringify({ ok: false, verb: 'sessions on', error: { code: 'IO_ERROR', message: reason } }) })
    let reads = failing.reads
    await failing.section.move()
    assert.equal(failing.section.view.error, reason)
    assert.ok(failing.reads > reads)
    assert.equal(failing.table.isOn, false)

    const slow = await aSection({ line: 'present' })
    slow.change = (argv) => {
      slow.does(argv)
      return { exitCode: -1, stdout: '', stderr: '', timedOut: true }
    }
    reads = slow.reads
    await slow.section.move()
    assert.ok(slow.section.view.error)
    assert.ok(slow.reads > reads)
    assert.equal(slow.table.isOn, true)
  }],
  ['[R16-T24] an answer that cannot be read is an error and no state', async () => {
    const lab = new SettingsLab()
    lab.garbage = 'oops'
    await lab.section.load()
    assert.ok(lab.section.view.error)
    assert.equal(lab.section.view.setup, null)
    assert.equal(lab.table.canMove, false)
    await lab.section.move()
    assert.deepEqual(lab.changes, [])
  }],
  ['[R16-T25] an account whose own store was never set up is asked once more as a terminal would', async () => {
    const lab = new SettingsLab()
    lab.named = { helper: 'on', line: 'missing', isSetUp: false, leaveKey: 'ctrl+\\' }
    lab.account.line = 'present'
    await lab.section.load()
    assert.deepEqual(lab.calls.map(({ dir }) => dir), ['/w/other', null])
    assert.equal(lab.section.view.setup?.isSetUp, true)
    await lab.section.move()
    assert.deepEqual(lab.calls.filter(({ argv }) => argv[1] === 'on'), [{ argv: ['sessions', 'on', '--yes', '--json'], dir: null }])
  }],
  ['an app that holds sessions without the start-up line can be turned off without adding it', async () => {
    for (const line of ['missing', 'changed', 'damaged'] as const) {
      const lab = await aSection({ helper: 'on', line })
      assert.equal(lab.table.canTurnOff, true, line)
      await lab.section.turnOff()
      assert.deepEqual([lab.changes, lab.section.view.question], [['sessions off --json'], null], line)
    }
    for (const [helper, line] of [['on', 'present'], ['on', 'no_line_for_shell'], ['off', 'missing']] as const) {
      assert.ok(!switchTable(setup(helper, line), 0).canTurnOff, line)
    }
  }],
  ['a start-up line that was taken out since the section was opened is asked about', async () => {
    const lab = await aSection({ line: 'present' })
    lab.account.line = 'missing'
    await lab.section.move()
    assert.ok(lab.section.view.question)
    assert.deepEqual(lab.changes, [])
  }],
  ['[R16-T26] the shortcut is set through the CLI', async () => {
    const lab = await aSection()
    await waitsInTheQueue(lab, () => lab.section.setLeaveKey('f5'), 'sessions config --leave-key f5 --json')
    assert.equal(lab.section.view.setup?.leaveKey, 'f5')
  }]
]

export const settingsChecks = (): Definition[] => [...tableChecks, ...actionChecks]
