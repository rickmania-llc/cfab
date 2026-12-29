import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { UsageWatch, USAGE_EVERY_MS, USAGE_REST_MS } from '../../src/main/system/UsageWatch'
import {
  claudeReset, levelOf, lowWarning, normalizeUsageSettings, parseAgyUsage, parseClaudeUsage, resetWords, usageMarks, wholePercent,
  type UsageClient, type UsageSettings, type UsageView
} from '../../src/shared/usage'
import { DEFAULT_SETTINGS, type SessionInfo, type Settings, type SettingsPatch } from '../../src/shared/ipc'
import { HandClock, settled } from './doubles'
import { ClientRefusedError, runBoundedCommand } from '../../src/main/agents/AgentCapabilityService'
import type { Definition } from './runner'

interface Form { usageAgy: boolean; usageHidden: string }
// Screen code belongs to the other type project, so it is loaded and not imported.
const { buildSettingsPatch, toForm, withLimit } = createRequire(import.meta.url)('../../src/renderer/workbench/settings/settingsForm') as {
  toForm: (settings: Settings) => Form
  buildSettingsPatch: (form: Form, before: Form) => SettingsPatch
  withLimit: (field: string, id: string, isShown: boolean) => string
}

const ZONE = 'America/New_York'
const NOW = new Date(2026, 11, 29, 12, 0).getTime()
const at = (month: number, day: number, hour: number, minute = 0, year = 2026): number => new Date(year, month - 1, day, hour, minute).getTime()

const claudeSays = (...lines: string[]): string => JSON.stringify({
  is_error: false,
  result: ['You are currently using your subscription to power your Claude Code usage', '', ...lines, '', "What's contributing to your usage?", 'Approximate, 80% used of nothing'].join('\n')
})
const WEEK = `Current week (all models): 45% used · day 5 of 7 · resets Jan 1, 2027, 4pm (${ZONE})`
const FABLE = `Current week (Fable): 0% used · resets Jan 1, 2027, 4pm (${ZONE})`
const SESSION = `Current session: 92% used · resets 3:59pm (${ZONE})`

const bucket = (id: string, window: string, more: Record<string, unknown>): Record<string, unknown> => ({ id, name: 'x', window, ...more })
const agySays = (...groups: unknown[]): string => JSON.stringify({ status: 'SUCCESS', command: { name: 'usage', data: { groups } } })
const GEMINI = { name: 'Gemini Models', buckets: [bucket('gemini-weekly', 'weekly', { remaining_fraction: 0.988, reset_time: '2027-01-02T18:34:06Z' }), bucket('gemini-5h', '5h', { remaining_fraction: 0.21 })] }

const claudeOf = (stdout: string): ReturnType<typeof parseClaudeUsage> => parseClaudeUsage(stdout, NOW, ZONE)
const labels = (answer: { limits: { label: string; left: number }[] }): [string, number][] => answer.limits.map(({ label, left }) => [label, Math.round(left * 10) / 10])
const viewOf = (claude: string): UsageView => ({ isChecking: false, readings: [{ client: 'claude', ...claudeOf(claude), checkedAt: NOW }] })

/** The service with programs that answer when they are told to. */
class UsageLab {
  readonly clock = new HandClock(NOW)
  readonly asked: { client: UsageClient; argv: string[]; env: NodeJS.ProcessEnv }[] = []
  settings: UsageSettings = { claude: true, agy: true, hidden: [] }
  installed: UsageClient[] = ['claude', 'agy']
  answers: Record<UsageClient, () => Promise<string>> = { claude: async () => claudeSays(WEEK), agy: async () => agySays(GEMINI) }
  isSeen = true
  readonly watch = new UsageWatch({
    clock: this.clock,
    env: { PATH: '/usr/bin', DISPLAY: ':0', WAYLAND_DISPLAY: 'wayland-0' },
    settings: async () => this.settings,
    find: async (client) => {
      if (!this.installed.includes(client)) throw new Error('unavailable')
      return client
    },
    run: async (executable, argv, _cwd, env) => {
      this.asked.push({ client: executable as UsageClient, argv, env })
      return this.answers[executable as UsageClient]()
    },
    isSeen: () => this.isSeen,
    onChanged: () => {}
  })

  static async started(over: Partial<Pick<UsageLab, 'settings' | 'installed' | 'answers'>> = {}): Promise<UsageLab> {
    const lab = Object.assign(new UsageLab(), over)
    lab.watch.start()
    await settled()
    return lab
  }

  count(client: UsageClient): number {
    return this.asked.filter((each) => each.client === client).length
  }

  state(client: UsageClient): string | undefined {
    return this.watch.view().readings.find((reading) => reading.client === client)?.state
  }
}

const bot = (id: string, look: string, client: string): SessionInfo => ({ id, look, client }) as unknown as SessionInfo

export function usageChecks(): Definition[] {
  return [
    ['[usage-claude] the weekly limits are read, and other lines with a percentage are not', () => {
      const answer = claudeOf(claudeSays(WEEK, FABLE))
      assert.equal(answer.state, 'known')
      assert.deepEqual(labels(answer), [['Week, all models', 55], ['Week, Fable', 100]])
      assert.equal(answer.limits[0].resets, at(1, 1, 16, 0, 2027))
      assert.deepEqual(answer.limits.map(({ id }) => id), ['claude:week (all models)', 'claude:week (fable)'])
    }],
    ['[usage-claude-5h] a plan with the limit of five hours shows it, and it can be the tightest', () => {
      const view = viewOf(claudeSays(SESSION, WEEK))
      assert.deepEqual(labels(view.readings[0]), [['5 hours', 8], ['Week, all models', 55]])
      assert.equal(view.readings[0].limits[0].resets, at(12, 29, 15, 59))
      assert.deepEqual(usageMarks(view, [], NOW).map(({ text, level }) => [text, level]), [['Claude 8%', 'veryLow']])
    }],
    ['[usage-claude-none] no limits is no failure, while old or unreadable numbers are unknown', () => {
      assert.equal(claudeOf(JSON.stringify({ result: 'Estimated cost: $0.0000' })).state, 'none')
      assert.equal(claudeOf(claudeSays('Showing last-known usage', WEEK)).state, 'unknown')
      assert.equal(claudeOf(JSON.stringify({ is_error: true, result: WEEK })).state, 'unknown')
      for (const text of ['', 'no json', '[]', '{"result":5}']) assert.equal(claudeOf(text).state, 'unknown', text)
    }],
    ['[usage-reset] times without a date or a year are the next ones, and foreign ones stay as they were told', () => {
      assert.equal(claudeReset(`9am (${ZONE})`, NOW, ZONE), at(12, 30, 9))
      assert.equal(claudeReset(`12:30am (${ZONE})`, NOW, ZONE), at(12, 30, 0, 30))
      assert.equal(claudeReset(`Jan 2 at 4pm (${ZONE})`, NOW, ZONE), at(1, 2, 16, 0, 2027))
      assert.equal(claudeReset('Jan 1, 4pm (Asia/Tokyo)', NOW, ZONE), 'Jan 1, 4pm (Asia/Tokyo)')
      assert.equal(claudeReset('soon', NOW, ZONE), 'soon')
    }],
    ['[usage-agy] groups and windows are read, and what has no share is left out', () => {
      const answer = parseAgyUsage(agySays(GEMINI, { name: 'Claude and GPT models', buckets: [bucket('3p-5h', '5h', { remaining_fraction: 1 }), bucket('a', '5h', {}), bucket('b', '5h', { remaining_fraction: 0.5, disabled: true })] }))
      assert.deepEqual(labels(answer), [['Gemini, week', 98.8], ['Gemini, 5 hours', 21], ['Claude and GPT, 5 hours', 100]])
      assert.equal(answer.limits[0].resets, Date.parse('2027-01-02T18:34:06Z'))
      assert.equal(answer.limits[2].resets, null)
      assert.equal(parseAgyUsage(agySays()).state, 'none')
      for (const text of ['', '{}', '{"status":"ERROR"}', '{"status":"SUCCESS","command":{"data":{"groups":4}}}']) assert.equal(parseAgyUsage(text).state, 'unknown', text)
    }],
    ['[usage-levels] yellow from 25 and red from 10, by the number that is shown', () => {
      assert.deepEqual([26, 25.4, 25, 11, 10.4, 10, 0].map(levelOf), ['fine', 'low', 'low', 'low', 'veryLow', 'veryLow', 'veryLow'])
      assert.deepEqual([0, 0.2, 54.6, 99.7, 100].map(wholePercent), [0, 1, 55, 99, 100])
    }],
    ['[usage-words] the reset is told by its hour, its weekday or its date', () => {
      assert.equal(resetWords(at(12, 29, 16), NOW), 'resets 4:00 PM')
      assert.equal(resetWords(at(1, 1, 16, 0, 2027), NOW), 'resets Fri 4:00 PM')
      assert.equal(resetWords(at(1, 9, 16, 0, 2027), NOW), 'resets Jan 9 4:00 PM')
      assert.equal(resetWords('soon', NOW), 'resets soon')
      assert.equal(resetWords(null, NOW), null)
    }],
    ['[usage-low] only a program that is low is told before a start, and hidden limits do not count', () => {
      const view = viewOf(claudeSays(SESSION, WEEK))
      assert.equal(lowWarning(view, [], 'claude', NOW), 'Claude Code has 8% left (5 hours), resets 3:59 PM.')
      assert.equal(lowWarning(view, ['claude:session'], 'claude', NOW), null)
      assert.equal(lowWarning(view, [], 'agy', NOW), null)
      assert.equal(lowWarning(view, [], 'codex', NOW), null)
      assert.deepEqual(usageMarks(view, ['claude:session', 'claude:week (all models)'], NOW), [])
    }],
    ['[usage-settings] damaged settings fall back piece by piece, and the form sends only what changed', () => {
      assert.deepEqual(normalizeUsageSettings({ claude: 'no', agy: false, hidden: ['b', 4, 'a', 'b'] }), { claude: true, agy: false, hidden: ['a', 'b'] })
      assert.deepEqual(normalizeUsageSettings(null), { claude: true, agy: true, hidden: [] })
      const form = toForm(DEFAULT_SETTINGS)
      const hidden = withLimit(withLimit(form.usageHidden, 'b', false), 'a', false)
      assert.deepEqual(buildSettingsPatch({ ...form, usageAgy: false, usageHidden: hidden }, form), { usage: { agy: false, hidden: ['a', 'b'] } })
      assert.equal(withLimit(withLimit(hidden, 'a', true), 'b', true), '')
      assert.deepEqual(buildSettingsPatch(form, form), {})
    }],
    ['[usage-ask] each program is asked at the start and every five minutes, unrecorded and without a screen', async () => {
      const lab = await UsageLab.started()
      assert.deepEqual([lab.state('claude'), lab.state('agy')], ['known', 'known'])
      for (const { env } of lab.asked) assert.deepEqual([env.CFAB_SESSIONS_RECORD, env.DISPLAY, env.WAYLAND_DISPLAY, env.PATH], ['off', undefined, undefined, '/usr/bin'])
      assert.ok(lab.asked.find(({ client }) => client === 'claude')?.argv.includes('--no-session-persistence'))
      await lab.clock.advance(USAGE_EVERY_MS - 1)
      assert.equal(lab.count('claude'), 1)
      await lab.clock.advance(1)
      assert.deepEqual([lab.count('claude'), lab.count('agy')], [2, 2])
    }],
    ['[usage-fail] a failed check leaves no old number, and an absent program no mark', async () => {
      const lab = await UsageLab.started({ installed: ['claude'] })
      assert.equal(lab.state('agy'), 'absent')
      lab.answers = { ...lab.answers, claude: async () => { throw new Error('Capability discovery timed out after 30 seconds') } }
      await lab.clock.advance(USAGE_EVERY_MS)
      const [claude] = lab.watch.view().readings
      assert.deepEqual([claude.state, claude.limits, claude.reason], ['unknown', [], 'It did not answer in time.'])
      assert.deepEqual(usageMarks(lab.watch.view(), [], NOW).map(({ text }) => text), ['Claude ?'])
    }],
    ['[usage-no-plan] an account without a subscription has no mark, whether the program answers or refuses', async () => {
      const lab = await UsageLab.started({
        answers: {
          claude: async () => JSON.stringify({ is_error: false, result: 'Estimated cost:        $0.0000\nUsage:                 0 input, 0 output' }),
          agy: async () => (await runBoundedCommand('/bin/sh', ['-c', 'echo "Error: Please sign in to view account usage." >&2; exit 1'], '/', process.env)).stdout
        }
      })
      await lab.watch.refresh()
      assert.deepEqual([lab.state('claude'), lab.state('agy')], ['none', 'none'])
      assert.deepEqual(usageMarks(lab.watch.view(), [], NOW), [])
      lab.answers.agy = async () => { throw new ClientRefusedError('Capability probe exited 1') }
      await lab.clock.advance(USAGE_EVERY_MS)
      assert.equal(lab.state('agy'), 'unknown')
    }],
    ['[usage-finished] a finished bot asks its own program, at most once a minute', async () => {
      const lab = await UsageLab.started()
      lab.watch.botsChanged([bot('1', 'working', 'claude'), bot('2', 'working', 'claude'), bot('3', 'working', 'codex')])
      await lab.clock.advance(10_000)
      lab.watch.botsChanged([bot('1', 'idle', 'claude'), bot('2', 'working', 'claude')])
      lab.watch.botsChanged([bot('1', 'idle', 'claude')])
      await settled()
      assert.equal(lab.count('claude'), 1)
      await lab.clock.advance(USAGE_REST_MS - 10_000)
      assert.deepEqual([lab.count('claude'), lab.count('agy')], [2, 1])
    }],
    ['[usage-refresh] an answer that has just come is not asked for again, and one question runs at a time', async () => {
      const lab = await UsageLab.started()
      await lab.watch.refresh()
      assert.equal(lab.count('claude'), 1)
      await lab.clock.advance(USAGE_REST_MS)
      const both = [lab.watch.refresh(), lab.watch.refresh()]
      assert.equal(lab.watch.view().isChecking, true)
      await Promise.all(both)
      assert.deepEqual([lab.count('claude'), lab.watch.view().isChecking], [2, false])
    }],
    ['[usage-unseen] nothing is asked while no window is seen, and what came due is asked on return', async () => {
      const lab = await UsageLab.started()
      lab.isSeen = false
      lab.watch.botsChanged([bot('1', 'working', 'claude')])
      lab.watch.botsChanged([])
      await lab.clock.advance(USAGE_REST_MS * 2)
      assert.equal(lab.count('claude'), 1)
      lab.isSeen = true
      lab.watch.windowSeen()
      await settled()
      assert.deepEqual([lab.count('claude'), lab.count('agy')], [2, 1])
    }],
    ['[usage-switch] a program that is turned off is forgotten and never asked, and quitting ends all', async () => {
      const lab = await UsageLab.started()
      lab.settings = { ...lab.settings, claude: false }
      await lab.watch.settingsChanged()
      assert.equal(lab.state('claude'), undefined)
      await lab.clock.advance(USAGE_EVERY_MS)
      assert.deepEqual([lab.count('claude'), lab.count('agy')], [1, 2])
      lab.settings = { ...lab.settings, claude: true }
      await lab.watch.settingsChanged()
      await settled()
      assert.deepEqual([lab.count('claude'), lab.state('claude')], [2, 'known'])
      lab.watch.stop()
      assert.equal(lab.clock.pending(), 0)
    }]
  ]
}
