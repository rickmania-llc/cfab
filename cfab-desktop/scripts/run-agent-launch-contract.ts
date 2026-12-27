import assert from 'node:assert/strict'
import { chmod, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import {
  DEFAULT_AGENT_LAUNCH_SETTINGS,
  isAgentClient,
  isLaunchRequestClosedError,
  mergeAgentLaunchSettings,
  normalizeAgentLaunchSettings,
  renderInitialPrompt,
  validateAgentRoleIntent
} from '../src/shared/agentLaunch'
import { DEFAULT_SETTINGS, type SessionInfo } from '../src/shared/ipc'
import { buildAgentLaunchCommand } from '../src/main/sessions/agentLaunchArgs'
import {
  CLAUDE_2_1_269_OPTIONS,
  normalizeLegacyClaudeArgs,
  tokenizeLegacyClaudeArgs
} from '../src/main/sessions/legacyClaudeArgs'
import { parseAgyCapabilities } from '../src/main/agents/agyCapabilities'
import { parseClaudeCapabilities } from '../src/main/agents/claudeCapabilities'
import { parseCodexCapabilityPages } from '../src/main/agents/codexCapabilities'
import { initialLaunchStartup, reduceLaunchStartup } from '../src/main/sessions/launchStartupState'
import {
  agentLaunchDialogKeyAction,
  canSubmitAgentLaunch,
  launchErrorText,
  withCapabilityTimeoutRetry
} from '../src/shared/agentLaunchForm'
import { CapabilityCache } from '../src/main/agents/capabilityCache'
import { AgentCapabilityService, type AgentCapabilityRecord } from '../src/main/agents/AgentCapabilityService'
import { AgentLaunchCoordinator } from '../src/main/sessions/AgentLaunchCoordinator'
import { LaunchRequestLedger } from '../src/main/sessions/launchRequestLedger'
import { SettingsStore } from '../src/main/SettingsStore'

type HarnessMode = 'contract' | 'fixtures' | 'real'
interface Check { id: string; description: string; pass: boolean; detail?: string }

function parseMode(argv: string[]): HarnessMode {
  const index = argv.indexOf('--mode')
  const mode = index >= 0 ? argv[index + 1] : 'contract'
  if (mode !== 'contract' && mode !== 'fixtures' && mode !== 'real') {
    throw new Error('--mode must be contract, fixtures, or real')
  }
  return mode
}

async function fixture<T>(name: string): Promise<T> {
  const path = resolve(process.cwd(), 'fixtures/agent-launch', name)
  return JSON.parse(await readFile(path, 'utf8')) as T
}

interface ClaudeCapabilityFixture {
  version: string
  modelOutput: string
  verboseModelOutput: string
  helpOutput: string
}

function claudeFixture(): Promise<ClaudeCapabilityFixture> {
  return fixture<ClaudeCapabilityFixture>('claude-2.1.278-capabilities.json')
}

function claudeModelText(result: string, helpOutput = 'Options:\n  --effort <level>  Effort level\n      (low, high)\n'): [string, string] {
  return [JSON.stringify({ type: 'result', subtype: 'success', is_error: false, local_command: 'model', result }), helpOutput]
}

async function runChecks(definitions: Array<[string, string, () => void | Promise<void>]>): Promise<Check[]> {
  const checks: Check[] = []
  for (const [id, description, check] of definitions) {
    try {
      await check()
      checks.push({ id, description, pass: true })
    } catch (error) {
      checks.push({ id, description, pass: false, detail: error instanceof Error ? error.message : String(error) })
    }
  }
  return checks
}

async function contractChecks(): Promise<Check[]> {
  const defaultChoices = { model: { kind: 'cliDefault' as const }, effort: { kind: 'cliDefault' as const } }
  const explicitChoices = {
    model: { kind: 'explicit' as const, value: 'model with spaces;$`' },
    effort: { kind: 'explicit' as const, value: 'high' }
  }
  const workflow = { kind: 'workflow' as const, workflow: 'planner' as const, taskSuffix: ' status /literal $literal 雪' }
  return runChecks([
    ['C1', 'per-client defaults merge without overwriting the other client', () => {
      const next = mergeAgentLaunchSettings(DEFAULT_AGENT_LAUNCH_SETTINGS, {
        enabledClients: 'both',
        defaults: { codex: { model: { kind: 'explicit', value: 'gpt-fixture' } } }
      })
      assert.equal(next.enabledClients, 'both')
      assert.deepEqual(next.defaults.claude, defaultChoices)
      assert.equal(next.defaults.codex.model.kind, 'explicit')
    }],
    ['C2', 'semantic workflow tokens vary only by client and preserve suffix literally', () => {
      assert.equal(renderInitialPrompt('claude', workflow), '/cfab-planner status /literal $literal 雪')
      assert.equal(renderInitialPrompt('codex', workflow), '$cfab-planner status /literal $literal 雪')
      assert.equal(renderInitialPrompt('agy', workflow), '/cfab-planner status /literal $literal 雪')
      assert.throws(() => validateAgentRoleIntent('factory', workflow), /does not match/)
    }],
    ['C3', 'all selector combinations are canonical and CLI default emits no override', () => {
      assert.deepEqual(buildAgentLaunchCommand({ client: 'claude', choices: defaultChoices, intent: { kind: 'none' } }).argv, [])
      assert.deepEqual(
        buildAgentLaunchCommand({ client: 'claude', choices: explicitChoices, intent: { kind: 'none' } }).argv,
        ['--model', 'model with spaces;$`', '--effort', 'high']
      )
      assert.deepEqual(
        buildAgentLaunchCommand({ client: 'codex', choices: explicitChoices, intent: { kind: 'none' } }).argv,
        ['--model', 'model with spaces;$`', '--config', 'model_reasoning_effort="high"']
      )
      assert.deepEqual(
        buildAgentLaunchCommand({ client: 'agy', choices: explicitChoices, intent: workflow }).argv,
        ['--model', 'model with spaces;$`', '--effort', 'high', '-i', '/cfab-planner status /literal $literal 雪']
      )
      assert.deepEqual(
        buildAgentLaunchCommand({ client: 'agy', choices: defaultChoices, intent: { kind: 'literal', text: '-safe-via-flag' } }).argv,
        ['-i', '-safe-via-flag']
      )
    }],
    ['C4', 'one complete prompt is the final argv element and leading hyphen is bounded', () => {
      const normal = buildAgentLaunchCommand({ client: 'codex', choices: defaultChoices, intent: workflow })
      assert.equal(normal.argv.filter((item) => item === normal.prompt).length, 1)
      assert.equal(normal.argv.at(-1), normal.prompt)
      assert.throws(() => buildAgentLaunchCommand({
        client: 'claude', choices: defaultChoices, intent: { kind: 'literal', text: '-unsafe' }
      }), /verified leading-hyphen/)
      assert.deepEqual(buildAgentLaunchCommand({
        client: 'claude', choices: defaultChoices, intent: { kind: 'literal', text: '-safe' }, allowLeadingHyphenOperand: true
      }).argv, ['--', '-safe'])
    }],
    ['C5', 'legacy tokenizer preserves quote/empty/backslash semantics and migrates one selector owner', () => {
      assert.deepEqual(tokenizeLegacyClaudeArgs(`--settings 'path with spaces' --debug "" \\literal`).map((token) => token.value),
        ['--settings', 'path with spaces', '--debug', '', '\\literal'])
      const normalized = normalizeLegacyClaudeArgs(`--settings 'path with spaces' --model opus --effort=high --verbose`)
      assert.equal(normalized.model, 'opus')
      assert.equal(normalized.effort, 'high')
      assert.deepEqual(normalized.argv, ['--settings', 'path with spaces', '--verbose'])
      assert.match(normalized.cleanedRaw, /--settings 'path with spaces'/)
      assert.throws(() => tokenizeLegacyClaudeArgs(`'unterminated`), /unmatched quote/)
    }],
    ['C6', 'legacy topology rejects positional, resume, cwd, print, marker, and unknown options', () => {
      for (const raw of ['prompt', '--resume', '--worktree branch', '--print', '--', '--future=value']) {
        assert.ok(normalizeLegacyClaudeArgs(raw).reasonCodes.length > 0, raw)
      }
      assert.deepEqual(normalizeLegacyClaudeArgs('--settings --model --model opus').model, 'opus')
      const addDir = normalizeLegacyClaudeArgs(`--add-dir /one '/two dirs' --verbose`)
      assert.deepEqual(addDir.reasonCodes, [])
      assert.deepEqual(addDir.argv, ['--add-dir', '/one', '/two dirs', '--verbose'])
      assert.equal(addDir.endsWithOpenOption, false)
      for (const raw of ['--add-dir /one', '--allowedTools Read', '--debug', '--add-dir /one --model opus']) {
        assert.equal(normalizeLegacyClaudeArgs(raw).endsWithOpenOption, true, raw)
      }
      assert.equal(normalizeLegacyClaudeArgs('--debug=api').endsWithOpenOption, false)
    }],
    ['C24', 'a trailing multi-value Claude extra cannot consume the prompt', () => {
      const build = (choices: typeof defaultChoices | typeof explicitChoices, allow: boolean) => buildAgentLaunchCommand({
        client: 'claude', choices, intent: workflow, claudeArgs: '--add-dir /one', allowLeadingHyphenOperand: allow
      }).argv
      assert.deepEqual(build(defaultChoices, true), ['--add-dir', '/one', '--', renderInitialPrompt('claude', workflow)])
      assert.throws(() => build(defaultChoices, false), /multi-value option/)
      assert.equal(build(explicitChoices, false).includes('--'), false, 'a following selector already ends the option')
    }],
    ['C7', 'startup projection never treats output as acknowledgement or emits automatic input', () => {
      const metadata = {
        schemaVersion: 1 as const, requestId: 'request', client: 'claude' as const,
        choices: defaultChoices, initialIntent: workflow, initialPrompt: '/cfab-planner status', cwd: '/tmp'
      }
      const queued = initialLaunchStartup(metadata, 1)
      assert.equal(queued?.state, 'queued-at-launch')
      assert.equal(reduceLaunchStartup(queued, { type: 'observation-timeout', at: 31_000 })?.state, 'delivery-unknown')
      assert.equal(reduceLaunchStartup(queued, { type: 'exit', at: 2, exitCode: 7 })?.state, 'exited-unconfirmed')
      assert.equal(initialLaunchStartup({ ...metadata, initialPrompt: undefined }, 1), undefined)
    }],
    ['C8', 'form keeps default/default launchable but blocks incompatible explicit evidence', () => {
      const preparation = {
        launchRequestId: 'r', context: { agentType: 'planner' as const, intent: workflow, cwd: '/tmp' },
        contextGeneration: 'g', settingsRevision: 1, launchSettings: DEFAULT_AGENT_LAUNCH_SETTINGS,
        availability: { claude: { available: true }, codex: { available: true }, agy: { available: true } }
      }
      assert.equal(canSubmitAgentLaunch({
        client: 'claude', choices: defaultChoices, saveDefaults: false, loadingCapabilities: false,
        committing: false, requiresLegacyChoiceConfirmation: false, needsNewPreparation: false
      }, preparation), true)
      assert.equal(canSubmitAgentLaunch({
        client: 'claude', choices: explicitChoices, saveDefaults: false, loadingCapabilities: false,
        committing: false, requiresLegacyChoiceConfirmation: false, needsNewPreparation: false
      }, preparation), false)
    }],
    ['C9', 'production retains one PTY spawn boundary and no automatic startup write', async () => {
      const spawnSource = await readFile(resolve(process.cwd(), 'src/main/sessions/spawn.ts'), 'utf8')
      const registrySource = await readFile(resolve(process.cwd(), 'src/main/sessions/SessionRegistry.ts'), 'utf8')
      const providerSource = await readFile(resolve(process.cwd(), 'src/renderer/terminal/AgentLaunchProvider.tsx'), 'utf8')
      const handlersSource = await readFile(resolve(process.cwd(), 'src/main/ipc/sessionHandlers.ts'), 'utf8')
      const coordinatorSource = await readFile(resolve(process.cwd(), 'src/main/sessions/AgentLaunchCoordinator.ts'), 'utf8')
      const cacheSource = await readFile(resolve(process.cwd(), 'src/main/agents/capabilityCache.ts'), 'utf8')
      assert.equal((spawnSource.match(/spawnPty\(/g) ?? []).length, 1)
      assert.equal(registrySource.includes('writeStagedCommand'), false)
      assert.equal(registrySource.includes("pty.write('\\r')"), false)
      assert.match(spawnSource, /agentType !== 'shell' && options\.launchCommand/)
      assert.match(providerSource, /return Promise\.resolve\(\{ kind: 'cancelled' \}\)/)
      assert.match(providerSource, /current\?\.interactionId === interactionId/)
      assert.match(handlersSource, /new WeakSet<Electron\.WebContents>/)
      assert.match(coordinatorSource, /this\.stopCleanupTimer\(args\.launchRequestId\)/)
      assert.match(cacheSource, /this\.loadPromise \?\?= this\.loadFromDisk\(\)/)
    }],
    ['C10', 'persisted launch settings and IPC client discriminants fail closed', () => {
      assert.equal(isAgentClient('claude'), true)
      assert.equal(isAgentClient('../codex'), false)
      assert.throws(() => normalizeAgentLaunchSettings({
        ...DEFAULT_AGENT_LAUNCH_SETTINGS,
        enabledClients: 'both',
        preferredClient: '../codex'
      }), /preferredClient/)
      assert.throws(() => normalizeAgentLaunchSettings({
        ...DEFAULT_AGENT_LAUNCH_SETTINGS,
        defaults: { ...DEFAULT_AGENT_LAUNCH_SETTINGS.defaults, codex: { model: { kind: 'forged' } } }
      }), /defaults\.codex\.model/)
    }],
    ['C22', 'malformed stored launch settings load with a visible issue instead of failing every read', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-settings-'))
      try {
        const path = join(root, 'settings.json')
        const stored = JSON.stringify({
          defaultCwd: '/kept', scrollbackRingSize: 4096,
          agentLaunch: { ...DEFAULT_AGENT_LAUNCH_SETTINGS, enabledClients: 'bogus' }
        })
        await writeFile(path, stored, 'utf8')
        const store = new SettingsStore(path)
        const loaded = await store.get()
        assert.match(loaded.agentLaunchIssue ?? '', /enabledClients/)
        assert.equal(loaded.agentLaunch.enabledClients, 'claude')
        assert.equal(loaded.defaultCwd, '/kept')
        assert.equal(loaded.scrollbackRingSize, 4096)
        assert.equal(await readFile(path, 'utf8'), stored, 'loading must not overwrite the stored value')
        const saved = await store.set({ agentLaunch: { enabledClients: 'both' } })
        assert.equal(saved.agentLaunchIssue, undefined)
        const reloaded = await new SettingsStore(path).get()
        assert.equal(reloaded.agentLaunchIssue, undefined)
        assert.equal(reloaded.agentLaunch.enabledClients, 'both')
        assert.equal(reloaded.defaultCwd, '/kept')

        const unreadable = new SettingsStore(join(root, 'corrupt-settings.json'))
        await writeFile(join(root, 'corrupt-settings.json'), '{', 'utf8')
        await assert.rejects(unreadable.get())
        await writeFile(join(root, 'corrupt-settings.json'), '{}', 'utf8')
        assert.equal((await unreadable.get()).agentLaunch.enabledClients, 'claude', 'a failed load must be retryable')
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C23', 'expired or cancelled requests report a closed error the modal can re-prepare from', async () => {
      let now = 1
      const ledger = new LaunchRequestLedger<SessionInfo>(() => now)
      const coordinator = new AgentLaunchCoordinator({
        settingsStore: { get: async () => structuredClone(DEFAULT_SETTINGS), set: async () => structuredClone(DEFAULT_SETTINGS) },
        capabilityService: {
          availability: async () => ({ available: true, executablePath: '/fixture/claude', version: '2.1.278' })
        } as unknown as AgentCapabilityService,
        sessionRegistry: { list: async () => [], createAgentSession: async () => { throw new Error('unused') }, setLaunchDefaultsSave: () => undefined },
        ledger
      })
      const prepare = (flowId: string) => coordinator.prepare(4, {
        flowId, source: { kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd: tmpdir() }
      })
      const expired = await prepare('expires')
      now += 11 * 60 * 1000
      const scope = { kind: 'launchRequest' as const, launchRequestId: expired.launchRequestId }
      await assert.rejects(coordinator.capabilitiesFor(4, { scope, client: 'claude' }), (error) => isLaunchRequestClosedError(error))
      assert.equal(coordinator.result(4, expired.launchRequestId).kind, 'expired')
      const cancelled = await prepare('cancels')
      coordinator.cancel(4, cancelled.launchRequestId)
      await assert.rejects(coordinator.capabilitiesFor(4, {
        scope: { kind: 'launchRequest', launchRequestId: cancelled.launchRequestId }, client: 'claude'
      }), (error) => isLaunchRequestClosedError(error))
      await assert.rejects(coordinator.capabilitiesFor(5, {
        scope: { kind: 'launchRequest', launchRequestId: cancelled.launchRequestId }, client: 'claude'
      }), (error) => !isLaunchRequestClosedError(error), 'another window must not be told to re-prepare')
    }],
    ['C25', 'a capability timeout retries once and errors read without the IPC wrapper', async () => {
      const ipc = (message: string) => new Error(`Error invoking remote method 'agentLaunch.capabilities': Error: ${message}`)
      let calls = 0
      assert.equal(await withCapabilityTimeoutRetry(async () => {
        calls += 1
        if (calls === 1) throw ipc('Capability discovery cancelled or timed out')
        return 'ok'
      }), 'ok')
      assert.equal(calls, 2)
      calls = 0
      await assert.rejects(withCapabilityTimeoutRetry(async () => {
        calls += 1
        throw ipc('codex executable is unavailable')
      }), /unavailable/)
      assert.equal(calls, 1, 'non-timeout failures are not retried')
      calls = 0
      await assert.rejects(withCapabilityTimeoutRetry(async () => {
        calls += 1
        throw ipc('Capability discovery timed out after 5 seconds')
      }), /timed out/)
      assert.equal(calls, 2, 'a second timeout is reported, not retried again')
      assert.equal(launchErrorText(ipc('codex executable is unavailable')), 'codex executable is unavailable')
      assert.equal(launchErrorText(new Error('plain')), 'plain')
    }],
    ['C11', 'dialog keys retain native control behavior and only background Enter submits', () => {
      assert.equal(agentLaunchDialogKeyAction({
        key: 'Enter', composing: false, committing: false, canSubmit: true,
        interactiveTarget: true
      }), 'none')
      assert.equal(agentLaunchDialogKeyAction({
        key: 'Escape', composing: false, committing: false, canSubmit: true, interactiveTarget: true
      }), 'cancel', 'Escape on a focused, closed select cancels the settled modal')
      assert.equal(agentLaunchDialogKeyAction({
        key: 'Escape', composing: false, committing: true, canSubmit: false, interactiveTarget: false
      }), 'none', 'Escape cannot cancel while committing')
      assert.equal(agentLaunchDialogKeyAction({
        key: 'Enter', composing: false, committing: false, canSubmit: true,
        interactiveTarget: false
      }), 'submit')
    }],
    ['C12', 'capability-cache concurrent puts retain complete deeply validated records', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-cache-'))
      try {
        const path = join(root, 'cache.json')
        const cache = new CapabilityCache(path)
        const record = (client: 'claude' | 'codex'): AgentCapabilityRecord => ({
          capabilityRef: `ref-${client}`,
          scopeKey: `scope-${client}`,
          client,
          executablePath: `/fixture/${client}`,
          version: client === 'claude' ? '2.1.269' : '0.154.0',
          contextGeneration: 'generation',
          discoveredAt: 1,
          source: client === 'claude' ? 'claude-local-model' : 'codex-app-server',
          status: 'available',
          models: [{ id: `model-${client}`, label: client, efforts: ['low', 'high'] }]
        })
        await Promise.all([cache.put(record('claude')), cache.put(record('codex'))])
        const reloaded = new CapabilityCache(path)
        assert.equal((await reloaded.get('scope-claude'))?.client, 'claude')
        assert.equal((await reloaded.get('scope-codex'))?.client, 'codex')
        const invalid = record('claude')
        invalid.models[0].efforts = Array.from({ length: 17 }, (_, index) => String(index))
        await cache.put(invalid)
        assert.equal((await new CapabilityCache(path).get('scope-claude'))?.models[0].efforts.length, 2)
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C13', 'ledger retains created results until session removal then expires the tombstone', async () => {
      let now = 1
      const ledger = new LaunchRequestLedger<{ id: string }>(() => now)
      const reserved = ledger.reservePrepare(7, 'flow', {
        kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd: '/tmp'
      })
      const preparation = {
        launchRequestId: reserved.entry.requestId,
        context: { agentType: 'planner' as const, intent: { kind: 'none' as const }, cwd: '/tmp' },
        contextGeneration: 'generation',
        settingsRevision: 0,
        launchSettings: DEFAULT_AGENT_LAUNCH_SETTINGS,
        availability: { claude: { available: true }, codex: { available: true }, agy: { available: true } }
      }
      ledger.setPreparationPromise(reserved.entry, Promise.resolve(preparation))
      await Promise.resolve()
      const commit = ledger.reserveCommit(reserved.entry.requestId, 7, { selected: true })
      ledger.setCommitPromise(commit.entry, Promise.resolve({
        kind: 'created', launchRequestId: reserved.entry.requestId, session: { id: 'session' },
        defaultsSave: { status: 'notRequested' }
      }))
      await Promise.resolve()
      now += 25 * 60 * 60 * 1000
      assert.equal(ledger.result(reserved.entry.requestId, 7).kind, 'created')
      assert.deepEqual(ledger.markSessionRemoved('session'), [reserved.entry.requestId])
      now += 25 * 60 * 60 * 1000
      assert.equal(ledger.result(reserved.entry.requestId, 7).kind, 'unknown')
      const cancelled = ledger.reservePrepare(7, 'cancel-flow', {
        kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd: '/tmp'
      })
      let resolvePreparation!: (value: typeof preparation) => void
      const pending = new Promise<typeof preparation>((resolve) => { resolvePreparation = resolve })
      ledger.setPreparationPromise(cancelled.entry, pending)
      assert.equal(ledger.cancel(cancelled.entry.requestId, 7), true)
      resolvePreparation({ ...preparation, launchRequestId: cancelled.entry.requestId })
      await Promise.resolve()
      assert.equal(ledger.result(cancelled.entry.requestId, 7).kind, 'cancelled')
    }],
    ['C14', 'coordinator rejects forged clients and preserves a created session after projection failure', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-coordinator-'))
      try {
        const settings = structuredClone(DEFAULT_SETTINGS)
        const sessions: SessionInfo[] = []
        const capabilityService = {
          availability: async (client: 'claude' | 'codex' | 'agy') => ({
            available: true,
            executablePath: `/fixture/${client}`,
            version: client === 'claude' ? '2.1.269' : client === 'codex' ? '0.154.0' : '1.5.25'
          })
        } as unknown as AgentCapabilityService
        const coordinator = new AgentLaunchCoordinator({
          settingsStore: {
            get: async () => structuredClone(settings),
            set: async () => structuredClone(settings)
          },
          capabilityService,
          sessionRegistry: {
            list: async () => structuredClone(sessions),
            createAgentSession: async (input) => {
              await input.beforeSpawn?.()
              const session: SessionInfo = {
                id: 'created-session', agentType: input.agentType, attachment: input.attachment,
                cwd: input.cwd, spawnedAt: 1, state: 'running', epicSlug: null,
                lastActivity: 'active', launchMetadata: input.launchMetadata,
                name: 'planner', hold: 'app', job: 'planner', look: 'working', need: null, since: 1, statusFrom: 'app',
                openElsewhere: 0, place: 1, sameConversation: [], nameWithout: null, canReopen: false
              }
              sessions.push(session)
              return structuredClone(session)
            },
            setLaunchDefaultsSave: () => { throw new Error('projection failed after creation') }
          }
        })
        const preparation = await coordinator.prepare(7, {
          flowId: 'flow', source: { kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd: root }
        })
        await assert.rejects(coordinator.capabilitiesFor(99, {
          scope: { kind: 'launchRequest', launchRequestId: preparation.launchRequestId }, client: 'claude'
        }), /another window/)
        await assert.rejects(coordinator.commit(7, {
          launchRequestId: preparation.launchRequestId,
          client: '../codex' as 'codex', choices: defaultChoices, saveDefaults: false
        }), /client must be claude, codex, or agy/)
        const result = await coordinator.commit(7, {
          launchRequestId: preparation.launchRequestId,
          client: 'claude', choices: defaultChoices, saveDefaults: false
        })
        assert.equal(result.kind, 'created')
        assert.equal(sessions.length, 1)
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C15', 'commit rejects explicit capability evidence after relevant settings context changes', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-context-'))
      try {
        const settings = structuredClone(DEFAULT_SETTINGS)
        let creates = 0
        const capabilityService = {
          availability: async (client: 'claude' | 'codex' | 'agy') => ({
            available: true,
            executablePath: `/fixture/${client}`,
            version: client === 'claude' ? '2.1.269' : client === 'codex' ? '0.154.0' : '1.5.25'
          }),
          discover: async (input: { client: 'claude' | 'codex' | 'agy'; contextGeneration: string }) => ({
            capabilityRef: 'capability', scopeKey: 'scope', client: input.client,
            executablePath: `/fixture/${input.client}`,
            version: input.client === 'claude' ? '2.1.269' : input.client === 'codex' ? '0.154.0' : '1.5.25',
            contextGeneration: input.contextGeneration, discoveredAt: Date.now(),
            source: input.client === 'claude'
              ? 'claude-local-model' as const
              : input.client === 'codex'
                ? 'codex-app-server' as const
                : 'agy-cli-models' as const,
            models: [{ id: 'explicit-model', label: 'Explicit', efforts: ['high'] }],
            status: 'available' as const, ageMs: 0, freshness: 'fresh' as const, limitations: []
          })
        } as unknown as AgentCapabilityService
        const coordinator = new AgentLaunchCoordinator({
          settingsStore: {
            get: async () => structuredClone(settings),
            set: async () => structuredClone(settings)
          },
          capabilityService,
          sessionRegistry: {
            list: async () => [],
            createAgentSession: async () => {
              creates += 1
              throw new Error('must not create')
            },
            setLaunchDefaultsSave: () => undefined
          }
        })
        const preparation = await coordinator.prepare(8, {
          flowId: 'stale-flow', source: { kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd: root }
        })
        const capability = await coordinator.capabilitiesFor(8, {
          scope: { kind: 'launchRequest', launchRequestId: preparation.launchRequestId }, client: 'claude'
        })
        settings.settingsRevision += 1
        settings.claudeArgs = '--verbose'
        const result = await coordinator.commit(8, {
          launchRequestId: preparation.launchRequestId,
          client: 'claude',
          choices: { model: { kind: 'explicit', value: 'explicit-model' }, effort: { kind: 'explicit', value: 'high' } },
          capabilityRef: capability.capabilityRef,
          saveDefaults: false
        })
        assert.equal(result.kind, 'preProcessFailed')
        assert.equal(creates, 0)
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C16', 'one absolute discovery deadline covers version and capability probes', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-deadline-'))
      try {
        const executable = join(root, 'claude')
        await writeFile(executable, '#!/bin/sh\nexit 0\n', 'utf8')
        await chmod(executable, 0o700)
        let calls = 0
        const runCommand = async (
          _executable: string,
          _argv: string[],
          _cwd: string,
          _env: NodeJS.ProcessEnv,
          signal?: AbortSignal
        ): Promise<{ stdout: string; stderr: string }> => {
          calls += 1
          if (calls === 1) {
            await new Promise((resolve) => setTimeout(resolve, 20))
            return { stdout: 'claude 2.1.269', stderr: '' }
          }
          return new Promise((resolve, reject) => {
            const keepAlive = setTimeout(() => reject(new Error('test deadline did not abort')), 1_000)
            const abort = (): void => {
              clearTimeout(keepAlive)
              reject(new Error('cancelled by absolute deadline'))
            }
            if (signal?.aborted) abort()
            else signal?.addEventListener('abort', abort, { once: true })
            void resolve
          })
        }
        const service = new AgentCapabilityService({
          cache: new CapabilityCache(join(root, 'cache.json')),
          env: { PATH: root },
          runCommand,
          discoveryTimeoutMs: 35
        })
        const started = Date.now()
        await assert.rejects(service.discover({
          client: 'claude', cwd: root, contextGeneration: 'generation'
        }), /cancelled or timed out|absolute deadline/)
        // Version, then the concurrent `/model` and `--help` probes.
        assert.equal(calls, 3)
        assert.ok(Date.now() - started < 100, 'deadline restarted between subprocesses')
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C17', 'cancelling one consumer does not abort another consumer of a shared probe', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-shared-probe-'))
      try {
        const executable = join(root, 'claude')
        await writeFile(executable, '#!/bin/sh\nexit 0\n', 'utf8')
        await chmod(executable, 0o700)
        const captured = await claudeFixture()
        let probeCalls = 0
        let resolveProbe!: () => void
        const probeGate = new Promise<void>((resolve) => { resolveProbe = resolve })
        const runCommand = async (
          _executable: string,
          argv: string[],
          _cwd: string,
          _env: NodeJS.ProcessEnv,
          signal?: AbortSignal
        ): Promise<{ stdout: string; stderr: string }> => {
          if (argv.includes('--version')) return { stdout: 'claude 2.1.269', stderr: '' }
          if (argv.includes('--help')) return { stdout: captured.helpOutput, stderr: '' }
          probeCalls += 1
          await Promise.race([
            probeGate,
            new Promise<never>((_resolve, reject) => {
              const abort = (): void => reject(new Error('shared probe aborted'))
              if (signal?.aborted) abort()
              else signal?.addEventListener('abort', abort, { once: true })
            })
          ])
          return { stdout: captured.modelOutput, stderr: '' }
        }
        const service = new AgentCapabilityService({
          cache: new CapabilityCache(join(root, 'cache.json')),
          env: { PATH: root },
          runCommand,
          discoveryTimeoutMs: 1_000
        })
        const firstController = new AbortController()
        const secondController = new AbortController()
        const first = service.discover({
          client: 'claude', cwd: root, contextGeneration: 'shared', signal: firstController.signal
        })
        const firstOutcome = first.then(() => 'resolved', () => 'cancelled')
        const second = service.discover({
          client: 'claude', cwd: root, contextGeneration: 'shared', signal: secondController.signal
        })
        for (let index = 0; index < 20 && probeCalls === 0; index += 1) {
          await new Promise((resolve) => setTimeout(resolve, 1))
        }
        assert.equal(probeCalls, 1)
        firstController.abort()
        resolveProbe()
        assert.equal(await firstOutcome, 'cancelled')
        assert.equal((await second).status, 'available')
        assert.equal(probeCalls, 1)
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C18', 'session removal during pending commit survives later created settlement', async () => {
      let now = 1
      const ledger = new LaunchRequestLedger<{ id: string }>(() => now)
      const reserved = ledger.reservePrepare(9, 'pending-removal', {
        kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd: '/tmp'
      })
      const preparation = {
        launchRequestId: reserved.entry.requestId,
        context: { agentType: 'planner' as const, intent: { kind: 'none' as const }, cwd: '/tmp' },
        contextGeneration: 'generation', settingsRevision: 0,
        launchSettings: DEFAULT_AGENT_LAUNCH_SETTINGS,
        availability: { claude: { available: true }, codex: { available: true }, agy: { available: true } }
      }
      ledger.setPreparationPromise(reserved.entry, Promise.resolve(preparation))
      await Promise.resolve()
      const commit = ledger.reserveCommit(reserved.entry.requestId, 9, { selected: true })
      ledger.markSessionCreated(reserved.entry.requestId, 'removed-while-pending')
      assert.deepEqual(ledger.markSessionRemoved('removed-while-pending'), [reserved.entry.requestId])
      ledger.setCommitPromise(commit.entry, Promise.resolve({
        kind: 'created', launchRequestId: reserved.entry.requestId,
        session: { id: 'removed-while-pending' }, defaultsSave: { status: 'notRequested' }
      }))
      await Promise.resolve()
      now += 25 * 60 * 60 * 1000
      assert.equal(ledger.result(reserved.entry.requestId, 9).kind, 'unknown')
    }],
    ['C19', 'compatible discovery survives CLI upgrades and never reuses another version cache', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-upgrade-'))
      try {
        const claudeBody = await claudeFixture()
        const codexBody = await fixture<{ pages: unknown[] }>('codex-0.154.0-model-list.json')
        for (const client of ['claude', 'codex'] as const) {
          const executable = join(root, client)
          await writeFile(executable, '#!/bin/sh\nexit 0\n', 'utf8')
          await chmod(executable, 0o700)
          // These are simulated upgrade versions, not assertions about released CLIs.
          const versions = client === 'claude' ? ['2.1.269', '2.1.270', '3.0.0'] : ['0.154.0', '0.154.1', '1.0.0']
          let version = versions[0]
          let probes = 0
          const deps = {
            env: { PATH: root },
            runCommand: async (_executable: string, argv: string[]) => {
              if (argv.includes('--version')) return { stdout: `${client} ${version}`, stderr: '' }
              assert.equal(client, 'claude')
              if (argv.includes('--help')) return { stdout: claudeBody.helpOutput, stderr: '' }
              probes += 1
              return { stdout: claudeBody.modelOutput, stderr: '' }
            },
            runModelList: async () => {
              assert.equal(client, 'codex')
              probes += 1
              return codexBody.pages
            }
          }
          const cachePath = join(root, `${client}-cache.json`)
          const expected = client === 'claude'
            ? parseClaudeCapabilities(claudeBody.modelOutput, claudeBody.helpOutput)
            : parseCodexCapabilityPages(codexBody.pages)
          const keys = new Set<string>()
          for (const [index, installedVersion] of versions.entries()) {
            version = installedVersion
            const input = { client, cwd: root, contextGeneration: 'unchanged-context' }
            const service = new AgentCapabilityService({ ...deps, cache: new CapabilityCache(cachePath) })
            const result = await service.discover(input)
            assert.equal(result.status, 'available')
            assert.equal(result.version, installedVersion)
            assert.deepEqual(result.models, expected.models)
            assert.equal(probes, index + 1, 'each upgrade must perform live discovery')
            keys.add(result.scopeKey)
            const reloaded = new AgentCapabilityService({ ...deps, cache: new CapabilityCache(cachePath) })
            assert.equal((await reloaded.discover(input)).capabilityRef, result.capabilityRef)
            assert.equal(probes, index + 1, 'same-version evidence should survive cache reload')
          }
          assert.equal(keys.size, versions.length)
        }
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C20', 'incompatible discovery is recoverable and CLI-default launches remain available', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-schema-'))
      try {
        for (const client of ['claude', 'codex'] as const) {
          const executable = join(root, client)
          await writeFile(executable, '#!/bin/sh\nexit 0\n', 'utf8')
          await chmod(executable, 0o700)
          let incompatible = true
          let probes = 0
          const service = new AgentCapabilityService({
            cache: new CapabilityCache(join(root, `${client}-cache.json`)),
            env: { PATH: root },
            runCommand: async (_executable, argv) => {
              if (argv.includes('--version')) return { stdout: `${client} 9.0.0`, stderr: '' }
              const [modelOutput, helpOutput] = incompatible
                ? claudeModelText('changed schema')
                : claudeModelText('Available: new-model.', '  --effort <level>  Effort\n      (new-effort)\n')
              if (argv.includes('--help')) return { stdout: helpOutput, stderr: '' }
              probes += 1
              return { stdout: modelOutput, stderr: '' }
            },
            runModelList: async () => {
              probes += 1
              return [incompatible ? { data: 'changed schema' } : { data: [{ id: 'new-model', supportedReasoningEfforts: ['new-effort'] }] }]
            }
          })
          const input = { client, cwd: root, contextGeneration: 'context' }
          assert.equal((await service.availability(client, root)).available, true)
          await assert.rejects(service.discover(input), /Claude capability result|Codex model\/list page omitted data/)
          const preparation = {
            launchRequestId: 'schema-failure', context: { agentType: 'planner' as const, intent: workflow, cwd: root },
            contextGeneration: 'context', settingsRevision: 1,
            launchSettings: { ...DEFAULT_AGENT_LAUNCH_SETTINGS, enabledClients: 'both' as const },
            availability: { claude: { available: true }, codex: { available: true }, agy: { available: true } }
          }
          const form = {
            client, choices: defaultChoices, saveDefaults: false, loadingCapabilities: false,
            committing: false, requiresLegacyChoiceConfirmation: false, needsNewPreparation: false,
            error: 'Discovery failed'
          }
          assert.equal(canSubmitAgentLaunch(form, preparation), true)
          assert.equal(canSubmitAgentLaunch({ ...form, choices: explicitChoices }, preparation), false)
          incompatible = false
          const recovered = await service.discover(input)
          assert.equal(probes, 2, 'failed discovery must not populate the cache')
          assert.equal(recovered.status, 'available')
          assert.equal(canSubmitAgentLaunch({
            ...form, capability: recovered,
            choices: { model: { kind: 'explicit', value: 'new-model' }, effort: { kind: 'explicit', value: 'new-effort' } }
          }, preparation), true)
        }
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C25', 'Antigravity (agy) capability parsing handles spinner output, effort flags, and cache round-trips', async () => {
      const modelsOut = '\r⠋ Fetching available models...\rgemini-4-neon-high             Gemini 4 Neon (High)\ngemini-4-carbon-medium         Gemini 4 Carbon (Medium)\n'
      const helpOut = 'Usage of agy:\n  --effort  Reasoning effort for the current CLI session (low|medium|high|xhigh|max)\n'
      const parsed = parseAgyCapabilities(modelsOut, helpOut)
      assert.deepEqual(parsed.models.map((m) => m.id), ['gemini-4-neon-high', 'gemini-4-carbon-medium'])
      assert.deepEqual(parsed.models[0].efforts, ['low', 'medium', 'high', 'xhigh', 'max'])
      const root = await mkdtemp(join(tmpdir(), 'cfab-agy-cache-'))
      try {
        const cache = new CapabilityCache(join(root, 'cache.json'))
        await cache.put({
          capabilityRef: 'ref-agy', scopeKey: 'scope-agy', client: 'agy',
          executablePath: '/fixture/agy', version: '1.5.25', contextGeneration: 'ctx',
          discoveredAt: 1, source: 'agy-cli-models', status: 'available', models: parsed.models
        })
        const reloaded = new CapabilityCache(join(root, 'cache.json'))
        const loaded = await reloaded.get('scope-agy')
        assert.equal(loaded?.client, 'agy')
        assert.equal(loaded?.source, 'agy-cli-models')
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }],
    ['C21', 'saved capabilities survive cwd, settings saves, and age until refresh or client/extras change', async () => {
      const root = await mkdtemp(join(tmpdir(), 'cfab-agent-saved-'))
      try {
        const executable = join(root, 'claude')
        await writeFile(executable, '#!/bin/sh\nexit 0\n', 'utf8')
        await chmod(executable, 0o700)
        const otherCwd = await mkdtemp(join(root, 'other dir '))
        const captured = await claudeFixture()
        let version = '2.1.278'
        let probes = 0
        let now = 1_000
        const settings = { ...structuredClone(DEFAULT_SETTINGS), defaultCwd: root }
        const capabilityService = new AgentCapabilityService({
          cache: new CapabilityCache(join(root, 'cache.json')),
          env: { PATH: root },
          now: () => now,
          runCommand: async (_executable, argv) => {
            if (argv.includes('--version')) return { stdout: `${version} (Claude Code)`, stderr: '' }
            if (argv.includes('--help')) return { stdout: captured.helpOutput, stderr: '' }
            probes += 1
            return { stdout: captured.modelOutput, stderr: '' }
          }
        })
        const coordinator = new AgentLaunchCoordinator({
          settingsStore: { get: async () => structuredClone(settings), set: async () => structuredClone(settings) },
          capabilityService,
          sessionRegistry: { list: async () => [], createAgentSession: async () => { throw new Error('unused') }, setLaunchDefaultsSave: () => undefined }
        })
        const launchCapabilities = async (flowId: string, cwd: string, refresh = false) => {
          const preparation = await coordinator.prepare(3, {
            flowId, source: { kind: 'new', agentType: 'planner', intent: { kind: 'none' }, cwd }
          })
          return coordinator.capabilitiesFor(3, {
            scope: { kind: 'launchRequest', launchRequestId: preparation.launchRequestId }, client: 'claude', refresh
          })
        }
        const first = await launchCapabilities('one', root)
        assert.equal(probes, 1)
        settings.settingsRevision += 5
        now += 30 * 24 * 60 * 60 * 1000
        const reused = await launchCapabilities('two', otherCwd)
        await coordinator.capabilitiesFor(3, { scope: { kind: 'settingsDefault' }, client: 'claude' })
        assert.equal(probes, 1, 'cwd, settings revision, and age must not force rediscovery')
        assert.equal(reused.capabilityRef, first.capabilityRef)
        assert.ok(reused.ageMs >= 30 * 24 * 60 * 60 * 1000)
        await launchCapabilities('three', root, true)
        assert.equal(probes, 2, 'Refresh must rediscover')
        settings.claudeArgs = '--verbose'
        await launchCapabilities('four', root)
        assert.equal(probes, 3, 'changed Claude extras must rediscover')
        version = '2.1.279'
        await launchCapabilities('five', root)
        assert.equal(probes, 4, 'a CLI upgrade must rediscover')
      } finally {
        await rm(root, { recursive: true, force: true })
      }
    }]
  ])
}

async function fixtureChecks(): Promise<Check[]> {
  return runChecks([
    ['F1', 'Claude option fixture exactly matches the committed scanner topology', async () => {
      const data = await fixture<{ version: string; options: unknown[]; leadingHyphenPromptBoundary: string }>('claude-2.1.269-options.json')
      assert.equal(data.version, '2.1.269')
      assert.equal(data.leadingHyphenPromptBoundary, '--')
      assert.equal(data.options.length, CLAUDE_2_1_269_OPTIONS.length)
      assert.deepEqual(data.options, CLAUDE_2_1_269_OPTIONS)
    }],
    ['F2', 'captured Claude /model text parses aliases with the help-listed efforts', async () => {
      const captured = await claudeFixture()
      const parsed = parseClaudeCapabilities(captured.modelOutput, captured.helpOutput)
      assert.deepEqual(parsed.models.map((model) => model.id), [
        'sonnet', 'opus', 'haiku', 'fable', 'best', 'sonnet[1m]', 'opus[1m]', 'fable[1m]', 'opusplan'
      ])
      assert.ok(parsed.models.every((model) => model.efforts.join() === 'low,medium,high,xhigh,max'))
      // The current model is only a display name, so no effective default is claimed.
      assert.equal(parsed.defaultModel, undefined)
      assert.deepEqual(parseClaudeCapabilities(captured.verboseModelOutput, captured.helpOutput), parsed, 'a --verbose extra yields an event array')
      assert.throws(() => parseClaudeCapabilities('[{"type":"system"}]', captured.helpOutput), /must be an object/)
      const withExclusions = claudeModelText('Available: sonnet, default, ultracode, sonnet, or a full model ID.')
      assert.deepEqual(parseClaudeCapabilities(...withExclusions).models.map((model) => model.id), ['sonnet'])
    }],
    ['F3', 'Codex baseline pages parse hidden/deduplicated model and effort data', async () => {
      const data = await fixture<{ pages: unknown[] }>('codex-0.154.0-model-list.json')
      const parsed = parseCodexCapabilityPages(data.pages, 'fictional-chatgpt')
      assert.deepEqual(parsed.models.map((model) => model.id), ['gpt-fixture'])
      assert.deepEqual(parsed.models[0].efforts, ['low', 'medium', 'high'])
    }],
    ['F4', 'startup fixtures require zero automatic input in every case', async () => {
      const data = await fixture<{ cases: Array<{ automaticInputBytes: number }> }>('startup-cases.json')
      assert.ok(data.cases.length >= 5)
      assert.ok(data.cases.every((entry) => entry.automaticInputBytes === 0))
    }],
    ['F5', 'real validation matrix keeps every baseline row unresolved until supervised evidence', async () => {
      const data = await fixture<{ baselines: Array<{ rows: Record<string, string> }> }>('real-validation-matrix.json')
      assert.equal(data.baselines.length, 2)
      for (const baseline of data.baselines) {
        assert.deepEqual(Object.keys(baseline.rows), ['V1', 'V2', 'V3', 'V4', 'V5', 'V6', 'V7', 'V8'])
        assert.ok(Object.values(baseline.rows).every((status) => status === 'NOT_RUN'))
      }
    }],
    ['F6', 'capability parsers tolerate additive fields and new model/effort identifiers', () => {
      const claude = parseClaudeCapabilities(
        JSON.stringify({
          futureEnvelope: { anything: true }, local_command: 'model',
          result: 'Current model: `Future` (effort: new-effort)\nUsage: /model <name>. Available: new-claude-model, claude-future-9-1, or a full model ID.'
        }),
        'Options:\n  --effort <level>   Effort level\n                     (new-effort, other)\n  --future-flag\n'
      )
      assert.deepEqual(claude.models.map((model) => model.id), ['new-claude-model', 'claude-future-9-1'])
      assert.deepEqual(claude.models[0].efforts, ['new-effort', 'other'])
      assert.equal(claude.models[0].label, 'new-claude-model')
      const codex = parseCodexCapabilityPages([{
        data: [{
          id: 'new-codex-model', isDefault: true, futureField: { nested: true },
          supportedReasoningEfforts: [{ reasoningEffort: 'new-effort', description: 'new optional field' }]
        }], nextCursor: 'page-two', futurePage: true
      }, { models: [{ id: 'model-without-effort' }], next_cursor: null }])
      assert.equal(codex.defaultModel, 'new-codex-model')
      assert.deepEqual(codex.models.map((model) => model.efforts), [['new-effort'], []])
      assert.deepEqual(parseClaudeCapabilities(...claudeModelText('Available: sonnet.', 'no effort flag')).models[0].efforts, [])
    }],
    ['F7', 'capability parsers reject incompatible required fields and exceeded bounds', () => {
      const invalidModels = [
        null, [], {}, { id: '' }, { id: 42 }, { id: 'x'.repeat(257) }, { id: 'bad\0id' },
        { id: 'model', isDefault: 'yes' }
      ]
      for (const model of invalidModels) {
        assert.throws(() => parseCodexCapabilityPages([{ data: [model] }]))
      }
      for (const alias of ['bad alias', '$(touch x)', '-p', 'x'.repeat(257), 'bad\0id', '']) {
        assert.throws(() => parseClaudeCapabilities(...claudeModelText(`Available: sonnet, ${alias}.`)))
      }
      for (const efforts of [null, 'high', [null], [1], [''], ['bad\0effort'], ['x'.repeat(65)], Array(17).fill('high')]) {
        assert.throws(() => parseCodexCapabilityPages([{ data: [{ id: 'model', supportedReasoningEfforts: efforts }] }]))
      }
      for (const listed of ['high, bad\0effort', `high, ${'x'.repeat(65)}`, Array(17).fill('high').join(', ')]) {
        assert.throws(() => parseClaudeCapabilities(...claudeModelText('Available: sonnet.', `  --effort <level>  Effort\n  (${listed})\n`)))
      }
      for (const raw of [
        'null', '[]', '{}', '{', '{"result":{"models":[]}}', '{"result":"no model list"}',
        '{"result":"Available: , or a full model ID."}', '{"local_command":"cost","result":"Available: sonnet."}'
      ]) {
        assert.throws(() => parseClaudeCapabilities(raw, ''))
      }
      for (const pages of [[], [null], [[]], [{}], [{ data: {} }], [{ data: [] }]]) {
        assert.throws(() => parseCodexCapabilityPages(pages))
      }
      const manyModels = Array.from({ length: 101 }, (_, index) => ({ id: `model-${index}` }))
      const manyAliases = manyModels.map((model) => model.id).join(', ')
      assert.throws(() => parseClaudeCapabilities(...claudeModelText(`Available: ${manyAliases}.`)), /100 models/)
      assert.throws(() => parseCodexCapabilityPages([{ data: manyModels }]), /100 models/)
      assert.throws(() => parseClaudeCapabilities(' '.repeat(524_289), ''), /512 KiB/)
      assert.throws(() => parseClaudeCapabilities(claudeModelText('Available: sonnet.')[0], ' '.repeat(524_289)), /512 KiB/)
      assert.throws(() => parseCodexCapabilityPages([{ data: [{ id: 'model' }], extra: 'x'.repeat(524_289) }]), /512 KiB/)
      assert.throws(() => parseClaudeCapabilities('{"is_error":true,"result":"Available: sonnet."}', ''), /returned an error/)
      assert.throws(() => parseCodexCapabilityPages([{ error: 'failed', data: [{ id: 'model' }] }]), /returned an error/)
      assert.throws(() => parseCodexCapabilityPages([{ data: [{ id: 'model' }], nextCursor: 'more' }]), /final cursor/)
      assert.throws(() => parseCodexCapabilityPages(Array(6).fill({ data: [{ id: 'model' }] })), /pagination/)
    }]
  ])
}

async function realChecks(): Promise<Check[]> {
  if (process.env.CFAB_AGENT_REAL !== '1') {
    return [{
      id: 'R0',
      description: 'supervised built-Electron real-client matrix',
      pass: true,
      detail: 'SKIPPED: set CFAB_AGENT_REAL=1 only inside the isolated, supervised native-runtime protocol'
    }]
  }
  return runChecks([
    ['R1', 'built Electron main entry exists before supervised automation', async () => {
      const entry = resolve(process.cwd(), 'out/main/index.js')
      await readFile(entry)
      assert.ok(process.env.CFAB_DIR, 'CFAB_DIR must target a private copied fictional store')
      assert.ok(process.env.CFAB_ELECTRON_USER_DATA, 'CFAB_ELECTRON_USER_DATA must target isolated userData')
    }]
  ])
}

async function main(): Promise<void> {
  const mode = parseMode(process.argv.slice(2))
  const checks = mode === 'contract' ? await contractChecks() : mode === 'fixtures' ? await fixtureChecks() : await realChecks()
  for (const check of checks) {
    console.log(`[${check.pass ? 'PASS' : 'FAIL'}] ${check.id} -- ${check.description}`)
    if (check.detail) console.log(`       ${check.detail}`)
  }
  const passed = checks.filter((check) => check.pass).length
  console.log(`${JSON.stringify({ harness: 'agent-launch', mode, passed, total: checks.length })}`)
  if (passed !== checks.length) process.exitCode = 1
}

main().catch((error: unknown) => {
  console.error('agent-launch harness crashed:', error instanceof Error ? error.message : String(error))
  process.exitCode = 1
})
