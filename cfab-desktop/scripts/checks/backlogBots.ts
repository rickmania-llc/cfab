import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { AgentCapabilityService } from '../../src/main/agents/AgentCapabilityService'
import { AgentLaunchCoordinator } from '../../src/main/sessions/AgentLaunchCoordinator'
import {
  jobOfWorkflow, renderInitialPrompt, validateAgentRoleIntent, workflowIntent, type AgentLaunchPreparation, type AgentLaunchSource, type WorkflowName
} from '../../src/shared/agentLaunch'
import { initialAgentLaunchForm } from '../../src/shared/agentLaunchForm'
import { backlogLaunch, sendForProposal, type BacklogAction, type BacklogLaunch } from '../../src/shared/backlog/backlogActions'
import { isItemName, isProposalId } from '../../src/shared/backlog/backlogIds'
import { sendBot, type Launched } from '../../src/shared/bots/sendBot'
import { DEFAULT_SETTINGS, type SessionInfo } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { aBot, REPO_ROOT } from './fixtures'
import type { Definition } from './runner'

type Kind<K extends BacklogAction['kind']> = Extract<BacklogAction, { kind: K }>

const PAIR = ['shop-api-12', 'shop-api-18'] as const
const PLAN: Kind<'plan'> = { kind: 'plan', project: 'shop-api', items: PAIR, epic: 'shop-upkeep', as: 'one' }
const CHECK: Kind<'check'> = { kind: 'check', project: 'shop-api', items: PAIR }
const COMPARE: Kind<'compare'> = { kind: 'compare', project: 'shop-api', proposal: 'p-4be19c27' }
const FILL: Kind<'fill'> = { kind: 'fill', project: 'shop-api', proposal: 'p-91d0a3ce' }
const WORKFLOWS: WorkflowName[] = ['planner', 'knowledge', 'factory', 'review', 'index', 'backlog']

function made(action: BacklogAction): BacklogLaunch {
  const launch = backlogLaunch(action)
  assert.ok(launch)
  return launch
}

const requestOf = (action: BacklogAction, client: 'claude' | 'codex' | 'agy' = 'claude'): string | undefined => renderInitialPrompt(client, made(action).intent)

/** What both sides agree on; the CLI's tests read the same file. */
interface Agreed { items: Record<string, boolean>; proposals: Record<string, boolean>; requests: Record<string, string> }
const agreed = (): Agreed => JSON.parse(readFileSync(join(REPO_ROOT, 'cfab/cfab-cli/tests/fixtures/backlog_names_1.json'), 'utf8')) as Agreed

/** What the launch dialog gets for a source, with the given agents switched on. */
async function prepared(account: ThrowawayAccount, source: AgentLaunchSource, enabledClients: 'claude' | 'all' = 'all', sessions: SessionInfo[] = []): Promise<AgentLaunchPreparation> {
  const settings = structuredClone(DEFAULT_SETTINGS)
  settings.agentLaunch.enabledClients = enabledClients
  const coordinator = new AgentLaunchCoordinator({
    settingsStore: { get: async () => settings, set: async () => settings },
    capabilityService: { availability: async () => ({ available: true }) } as unknown as AgentCapabilityService,
    sessionRegistry: { list: async () => sessions, createAgentSession: async () => { throw new Error('not expected') }, setLaunchDefaultsSave: () => {} }
  })
  return coordinator.prepare(1, { flowId: 'flow', source: source.kind === 'new' ? { cwd: account.root, ...source } : source })
}

const CHOSEN: AgentLaunchSource = { kind: 'new', agentType: 'planner', intent: workflowIntent('planner'), client: 'codex', name: 'Plan 2 items of shop-api' }

/** Starts the bot of a comparison; the user answers the dialog with *result*. */
async function startedFor(result: Launched): Promise<{ bot: SessionInfo | null; discards: number }> {
  let discards = 0
  const deps = {
    bots: () => [], ask: async () => 'send' as const, launch: async () => result, spawnShell: async () => aBot(),
    open: () => {}, handOver: async () => null, tell: () => {}
  }
  const bot = await sendForProposal(() => sendBot(deps, made(COMPARE)), async () => { discards += 1 })
  return { bot, discards }
}

export function backlogBotChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R11-T1] the request to plan one feature', () => {
      const { agentType, attachment, name } = made(PLAN)
      assert.equal(requestOf(PLAN), '/cfab-planner plan backlog items shop-api-12,shop-api-18 epic shop-upkeep as one')
      assert.deepEqual([agentType, attachment, name], ['planner', { type: 'epic', ref: 'shop-upkeep' }, 'Plan 2 items of shop-api'])
    }],
    ['[R11-T2] the request to plan groups without an epic', () => {
      const action: BacklogAction = { ...PLAN, epic: null, as: 'groups' }
      assert.equal(requestOf(action), '/cfab-planner plan backlog items shop-api-12,shop-api-18 as groups')
      assert.deepEqual(made(action).attachment, { type: 'project', ref: 'shop-api' })
    }],
    ['[R11-T3] the request to check items', () => {
      const { agentType, attachment, name } = made(CHECK)
      assert.equal(requestOf(CHECK), '/cfab-backlog check shop-api shop-api-12 shop-api-18')
      assert.deepEqual([agentType, attachment, name], ['review', { type: 'project', ref: 'shop-api' }, 'Check 2 items of shop-api'])
    }],
    ['[R11-T4] the request to compare', () => {
      assert.equal(requestOf(COMPARE), '/cfab-backlog compare shop-api proposal p-4be19c27')
      assert.deepEqual([made(COMPARE).agentType, made(COMPARE).name], ['review', 'Compare a list with shop-api'])
    }],
    ['[R11-T5] the request to fill', () => {
      assert.equal(requestOf(FILL), '/cfab-backlog fill shop-api proposal p-91d0a3ce')
      assert.deepEqual([made(FILL).agentType, made(FILL).name], ['review', 'First fill of shop-api'])
    }],
    ['[R11-T6] each agent gets its own first character', () => {
      const one: BacklogAction = { ...CHECK, items: ['shop-api-12'] }
      assert.match(requestOf(one, 'codex') ?? '', /^\$cfab-backlog check/)
      assert.match(requestOf(one, 'agy') ?? '', /^\/cfab-backlog check/)
      assert.equal(made(one).name, 'Check 1 item of shop-api')
    }],
    ['[R11-T7] a bad name makes no launch', () => {
      const bad: BacklogAction[] = [
        { ...CHECK, items: ['shop-api-0'] }, { ...CHECK, items: ['shop-api-1', '--all'] }, { ...CHECK, project: '../x' },
        { ...PLAN, epic: 'a b' }, { ...COMPARE, proposal: 'p-XYZ' }, { ...FILL, proposal: 'p-XYZ' }
      ]
      for (const action of bad) assert.equal(backlogLaunch(action), null, JSON.stringify(action))
    }],
    ['[R11-T8] names agree with the CLI', () => {
      const { items, proposals } = agreed()
      for (const [name, isGood] of Object.entries(items)) assert.equal(isItemName(name), isGood, name)
      for (const [name, isGood] of Object.entries(proposals)) assert.equal(isProposalId(name), isGood, name)
    }],
    ['the requests are those that the CLI knows', () => {
      const sent: Record<string, BacklogAction> = { plan: PLAN, 'plan groups': { ...PLAN, epic: null, as: 'groups' }, check: CHECK, compare: COMPARE, fill: FILL }
      assert.deepEqual(Object.fromEntries(Object.entries(sent).map(([name, action]) => [name, requestOf(action)])), agreed().requests)
    }],
    ['[R11-T9] no items make no launch', () => {
      assert.deepEqual([backlogLaunch({ ...PLAN, items: [] }), backlogLaunch({ ...CHECK, items: [] })], [null, null])
    }],
    ['[R11-T10] 500 items fit into a request', () => {
      const project = 'p'.repeat(40)
      const items = Array.from({ length: 500 }, (_, at) => `${project}-${at + 1}`)
      const request = requestOf({ kind: 'plan', project, items, epic: null, as: 'one' }) ?? ''
      assert.ok(request.endsWith('-500 as one') && Buffer.byteLength(request) <= 65_536)
    }],
    ['[R11-T11] no title, sender or text is in a request', () => {
      // Callers hand over whole objects; what else they hold must not come through.
      const more = { title: 'Secret title', sender: 'Lee', text: 'Secret title' }
      const told = [PLAN, CHECK, COMPARE, FILL].map((action) => JSON.stringify(made({ ...action, ...more } as BacklogAction)))
      for (const text of told) assert.doesNotMatch(text, /Secret title|Lee/)
    }],
    ['[R11-T12] the workflow backlog belongs to the job review', () => {
      assert.deepEqual(WORKFLOWS.map(jobOfWorkflow), ['planner', 'knowledge', 'factory', 'review', 'index', 'review'])
    }],
    ['[R11-T13] review with the workflow backlog is accepted', () => {
      assert.doesNotThrow(() => validateAgentRoleIntent('review', workflowIntent('backlog', ' check shop-api')))
    }],
    ['[R11-T14] another role with the workflow backlog is refused', () => {
      for (const role of ['planner', 'knowledge', 'factory', 'index']) {
        assert.throws(() => validateAgentRoleIntent(role, workflowIntent('backlog')), /does not match/, role)
      }
      assert.throws(() => validateAgentRoleIntent('backlog', workflowIntent('backlog')), /non-shell role/)
    }],
    ['[R11-T15] the present workflows stay as they are', () => {
      for (const role of WORKFLOWS.slice(0, 5)) assert.doesNotThrow(() => validateAgentRoleIntent(role, workflowIntent(role)), role)
      assert.throws(() => validateAgentRoleIntent('factory', workflowIntent('review')), /does not match/)
    }],
    ['[R11-T16] a bot is started again with its request', async () => {
      const intent = made(CHECK).intent
      const launchMetadata = { schemaVersion: 1, requestId: 'r', client: 'claude', choices: DEFAULT_SETTINGS.agentLaunch.defaults.claude, initialIntent: intent, cwd: account.root, agentType: 'review' } as const
      const session = (id: string, more: Partial<SessionInfo>): SessionInfo => aBot({ id, agentType: 'review', job: 'review', hold: 'app', cwd: account.root, ...more })
      const sessions = [session('new', { launchMetadata }), session('old', { stagedCommand: '/cfab-review 3f9a1c0b' })]
      const again = async (sessionId: string): Promise<unknown> => (await prepared(account, { kind: 'restart', sessionId }, 'all', sessions)).context.intent
      assert.deepEqual(await again('new'), { kind: 'workflow', workflow: 'backlog', taskSuffix: ' check shop-api shop-api-12 shop-api-18' })
      assert.deepEqual(await again('old'), { kind: 'workflow', workflow: 'review', taskSuffix: ' 3f9a1c0b' })
    }],
    ['[R11-T17] the form takes the agent and the name chosen before', async () => {
      const { client, name } = initialAgentLaunchForm(await prepared(account, CHOSEN))
      assert.deepEqual([client, name], ['codex', 'Plan 2 items of shop-api'])
    }],
    ['[R11-T18] an agent that is switched off is not chosen', async () => {
      const { client, name } = initialAgentLaunchForm(await prepared(account, CHOSEN, 'claude'))
      assert.deepEqual([client, name], ['claude', 'Plan 2 items of shop-api'])
    }],
    ['[R11-T19] a source without both gives the present form', async () => {
      const { client, name } = initialAgentLaunchForm(await prepared(account, { kind: 'new', agentType: 'planner', intent: workflowIntent('planner') }))
      assert.deepEqual([client, name], [DEFAULT_SETTINGS.agentLaunch.preferredClient, ''])
    }],
    ['[R11-T20] a dialog that is called off discards the proposal', async () => {
      assert.deepEqual(await startedFor({ kind: 'cancelled' }), { bot: null, discards: 1 })
    }],
    ['[R11-T21] a started bot keeps its proposal', async () => {
      const { bot, discards } = await startedFor({ kind: 'created', session: aBot({ id: 'new' }) })
      assert.deepEqual([bot?.id, discards], ['new', 0])
    }]
  ]
}
