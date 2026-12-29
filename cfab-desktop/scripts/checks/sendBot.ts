import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { StepFacts } from '../../src/shared/bots/nextStep'
import { openViewAfter } from '../../src/shared/bots/openView'
import { clicked, sendBot, type Launched, type LaunchOptions, type SendBotDeps, type StepToStart } from '../../src/shared/bots/sendBot'
import type { BotLink, SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { settled } from './doubles'
import { aBot, DESKTOP_ROOT } from './fixtures'
import type { Definition } from './runner'
import { putFile, withStarts } from './startLab'

const ON: BotLink = { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts', title: 'Stock Alerts', epicTitle: null, here: true, inBranch: true, did: ['create-feature'] }
const NEW = aBot({ id: 'new', job: 'factory', look: 'working' })
const planner = (over: Partial<SessionInfo> = {}): SessionInfo => aBot({ id: 'old', link: ON, ...over })
const FACTS: StepFacts = {
  epic: 'store-ops', runs: [],
  feature: { slug: 'stock-alerts', type: 'standard', status: 'complete', frd_content: 'x', rds: [], plans: [], factory_runs: [], folder: '/s' }
}
const TO_FACTORY: StepToStart = { step: { job: 'factory', plan: 'plan-a' }, facts: FACTS, on: 'Stock Alerts' }
const TO_PLANNER: StepToStart = { step: { job: 'planner', why: 'write', missing: 'rd' }, facts: FACTS, on: 'Stock Alerts' }

/** The user in front of the dialogs: *isTicked* is the box at the click, *atClick* what the bots have become by then. */
class Desk {
  readonly happened: string[] = []
  isTicked = true
  result: Launched = { kind: 'created', session: NEW }
  answer: 'open' | 'send' | 'cancel' = 'send'
  atClick: SessionInfo[] | undefined
  left: string | null = null
  bots: SessionInfo[]

  constructor(bots: SessionInfo[]) {
    this.bots = bots
  }

  readonly deps: SendBotDeps = {
    bots: () => this.bots,
    ask: async ({ text }) => { this.happened.push(`ask: ${text}`); return this.answer },
    launch: async (_source, options) => this.launch(options),
    spawnShell: async () => NEW,
    open: (id) => void this.happened.push(`open ${id}`),
    handOver: async (oldId, newId) => { this.happened.push(`end ${oldId} for ${newId}`); return this.left },
    tell: (text) => void this.happened.push(`tell: ${text}`)
  }

  private async launch(options?: LaunchOptions): Promise<Launched> {
    this.happened.push('dialog')
    if (this.result.kind === 'cancelled') return this.result
    this.bots = this.atClick ?? this.bots
    const click = await clicked(options, this.bots.find(({ id }) => id === options?.oldId), this.isTicked)
    return typeof click === 'string' ? { kind: 'cancelled' } : { ...this.result, ...click }
  }

  async send(wanted: Parameters<typeof sendBot>[1] = TO_FACTORY): Promise<string[]> {
    await sendBot(this.deps, wanted)
    await settled()
    return this.happened
  }
}

function sourcesOf(folder: string): { name: string; text: string }[] {
  return readdirSync(join(DESKTOP_ROOT, folder), { recursive: true, encoding: 'utf8' })
    .filter((name) => /\.tsx?$/.test(name)).map((name) => ({ name, text: readFileSync(join(DESKTOP_ROOT, folder, name), 'utf8') }))
}
const withText = (folder: string, pattern: RegExp): string[] => sourcesOf(folder).filter(({ text }) => pattern.test(text)).map(({ name }) => name).sort()

export function sendBotChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R11-T32] the state at the click decides', async () => {
      const desk = new Desk([planner()])
      desk.atClick = [planner({ look: 'working' })]
      assert.deepEqual(await desk.send(), ['dialog', 'open new'])
    }],
    ['[R11-T33] a second bot for the same job on the same work is announced', async () => {
      const wanted = { agentType: 'planner', on: 'Stock Alerts', attachment: { type: 'feature', ref: 'store-ops/stock-alerts' }, intent: { kind: 'none' } } as const
      const asked = 'ask: A planner is already on Stock Alerts.'
      const answers: string[][] = []
      for (const answer of ['open', 'send', 'cancel'] as const) {
        const desk = new Desk([planner({ look: 'working' })])
        desk.answer = answer
        answers.push(await desk.send(wanted))
      }
      assert.deepEqual(answers, [[asked, 'open old'], [asked, 'dialog', 'open new'], [asked]])
    }],
    ['[R11-T35] the bot that hands over is no second bot, unless it is to stay', async () => {
      const question = 'ask: A planner is already on Stock Alerts.'
      const asked: string[][] = []
      for (const isTicked of [true, false]) {
        const desk = new Desk([planner()])
        desk.isTicked = isTicked
        asked.push(await desk.send(TO_PLANNER))
      }
      assert.deepEqual(asked, [['dialog', 'open new', 'end old for new'], ['dialog', question, 'open new']])
    }],
    ['[R11-T35] a bot that works is asked about once, before the dialog', async () => {
      const desk = new Desk([planner({ look: 'working' })])
      assert.deepEqual(await desk.send({ ...TO_PLANNER, from: desk.bots[0] }), ['ask: A planner is already on Stock Alerts.', 'dialog', 'open new'])
    }],
    ['[R11-T37] a dialog that is cancelled, refused or already open ends no bot', async () => {
      const desk = new Desk([planner()])
      desk.result = { kind: 'cancelled' }
      assert.deepEqual(await desk.send(), ['dialog'])
      const provider = readFileSync(join(DESKTOP_ROOT, 'src/renderer/terminal/AgentLaunchProvider.tsx'), 'utf8')
      assert.match(provider, /if \(pendingPromise\.current\) \{[^}]*kind: 'cancelled'/)
    }],
    ['[R11-T38] after the start the new desk opens and the hand-over is asked for', async () => {
      const desk = new Desk([planner()])
      assert.deepEqual(await desk.send(), ['dialog', 'open new', 'end old for new'])
      const kept = new Desk([planner()])
      kept.left = 'The planner is working again, so it was left running.'
      assert.equal((await kept.send()).at(-1), `tell: ${kept.left}`)
    }],
    ['[R11-T39] a bot that was started in a terminal opens nothing', () => {
      const list = readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/botsStore.ts'), 'utf8')
      assert.doesNotMatch(list, /openBot|showBot|\.focus\(/)
      const listening = readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/openBotStore.ts'), 'utf8').match(/events\.on\('[^']+'/g)
      assert.deepEqual(listening, ["events.on('session:removed'"])
      assert.equal(openViewAfter({ id: null }, { what: 'removed', id: 'x' }).id, null)
    }],
    ['[R11-T40] no bot starts without the button of the dialog', async () => {
      await withStarts(account, {}, async ({ lab, terminals }) => {
        const states = [{ rds: [] }, { plans: [{ slug: 'plan-a', status: 'complete' }] }, { factory_runs: [{ run_id: 'r1', plan_slug: 'plan-a', status: 'completed', pipeline_version: 'v2' }] }]
        lab.write('0123456789abcdef', { ...lab.live(), link: { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts' } })
        for (const state of states) {
          putFile(join(lab.root, 'store/planning/epics/store-ops/features/stock-alerts/feature.json'), JSON.stringify({ slug: 'stock-alerts', name: 'Stock Alerts', ...state }))
          lab.directory.changed()
          lab.directory.knowledgeChanged('storefront')
          await lab.clock.advance(30_000)
          await settled()
        }
        assert.equal(terminals.length, 0)
      })
      assert.deepEqual(withText('src/renderer', /agentLaunch\.commit\(/), ['terminal/AgentLaunchProvider.tsx'])
      assert.deepEqual(withText('src/main', /agentLaunchService\.commit\(|[cC]oordinator\.commit\(/), ['ipc/sessionHandlers.ts'])
    }],
    ['[R11-T41] every start in the screens goes through the one way', () => {
      assert.deepEqual(withText('src/renderer', /openAgentLaunch\b/), ['bots/useSendBot.tsx', 'terminal/AgentLaunchContext.ts', 'terminal/AgentLaunchProvider.tsx'])
      assert.deepEqual(withText('src/renderer', /sessions\.spawn\(/), ['bots/OpenBotView.tsx', 'bots/useSendBot.tsx'])
      assert.deepEqual(withText('src/renderer', /useOpenTerminal|Create RDs|Create Plans|Review run|Run in Code Factory|\/> (RDs|Plans)$/m), [])
    }]
  ]
}
