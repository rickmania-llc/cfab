import type {
  AgentCapabilityResponse,
  AgentChoices,
  AgentClient,
  AgentLaunchCommitArgs,
  AgentLaunchCommitResult,
  AgentLaunchMetadata,
  AgentLaunchPreparation,
  AgentLaunchPrepareArgs,
  AgentLaunchRequestResult,
  CapabilityScope,
  ReviewedLaunchContext
} from '../../shared/agentLaunch'
import type { SessionInfo, Settings, SettingsPatch } from '../../shared/ipc'
import {
  cloneAgentChoices,
  isAgentClient,
  isClientEnabled,
  AGENT_CLIENTS,
  clientsFor,
  isAgentJob,
  whyNotClient,
  type NonShellAgentType,
  LAUNCH_REQUEST_CLOSED,
  legacyInitialIntent,
  validateAgentRoleIntent
} from '../../shared/agentLaunch'
import type { AgentCapabilityService } from '../agents/AgentCapabilityService'
import {
  buildAgentLaunchCommand,
  prepareReviewedCwd,
  revalidateReviewedCwd,
  type ReviewedCwd
} from './agentLaunchArgs'
import { isSize } from './held/wire'
import { normalizeLegacyClaudeArgs } from './legacyClaudeArgs'
import { fingerprint, LaunchRequestLedger, type LaunchLedgerEntry } from './launchRequestLedger'

interface SettingsPort {
  get(): Promise<Settings>
  set(patch: SettingsPatch): Promise<Settings>
}

interface SessionRegistryPort {
  list(): Promise<SessionInfo[]>
  createAgentSession(input: {
    agentType: Exclude<SessionInfo['agentType'], 'shell'>
    attachment?: SessionInfo['attachment']
    cwd: string
    executable: string
    argv: string[]
    launchMetadata: AgentLaunchMetadata
    view?: AgentLaunchCommitArgs['view']
    name?: string
    beforeSpawn?: () => Promise<void>
  }): Promise<SessionInfo>
  setLaunchDefaultsSave(id: string, defaultsSave: import('../../shared/agentLaunch').DefaultsSaveResult): void
}

export interface AgentLaunchCoordinatorDeps {
  settingsStore: SettingsPort
  capabilityService: AgentCapabilityService
  sessionRegistry: SessionRegistryPort
  ledger?: LaunchRequestLedger<SessionInfo>
  /** Whether Antigravity can do the first index of a project. */
  hasAgyIndexSkill?: () => Promise<boolean>
}

interface SaveRetryRecord {
  client: AgentClient
  desired: AgentChoices
  prior: AgentChoices
  expectedSettingsRevision: number
}

/** Exact client versions whose `--` end-of-options boundary before the prompt was observed to work. */
const VERIFIED_OPERAND_BOUNDARY: Record<AgentClient, readonly string[]> = {
  claude: ['2.1.269', '2.1.278'],
  codex: ['0.154.0'],
  agy: []
}

export class AgentLaunchCoordinator {
  private readonly deps: AgentLaunchCoordinatorDeps
  private readonly ledger: LaunchRequestLedger<SessionInfo>
  private readonly reviewedCwds = new Map<string, ReviewedCwd>()
  private readonly capabilities = new Map<string, Map<AgentClient, AgentCapabilityResponse>>()
  private readonly saveRetries = new Map<string, SaveRetryRecord>()
  private readonly requestOwners = new Map<string, number>()
  private readonly abortControllers = new Map<string, AbortController>()
  private readonly cleanupTimers = new Map<string, NodeJS.Timeout>()

  constructor(deps: AgentLaunchCoordinatorDeps) {
    this.deps = deps
    this.ledger = deps.ledger ?? new LaunchRequestLedger<SessionInfo>()
  }

  async prepare(ownerId: number, args: AgentLaunchPrepareArgs): Promise<AgentLaunchPreparation> {
    // reservePrepare is deliberately synchronous and precedes the first await.
    const reserved = this.ledger.reservePrepare(ownerId, args.flowId, args.source)
    if (reserved.joined) {
      if (reserved.entry.preparation) return reserved.entry.preparation
      if (reserved.entry.preparationPromise) return reserved.entry.preparationPromise
      throw new Error('Launch preparation is unavailable')
    }
    this.requestOwners.set(reserved.entry.requestId, ownerId)
    const controller = new AbortController()
    this.abortControllers.set(reserved.entry.requestId, controller)
    const cleanupTimer = setTimeout(() => this.cleanupRequest(reserved.entry.requestId), 10 * 60 * 1000)
    cleanupTimer.unref()
    this.cleanupTimers.set(reserved.entry.requestId, cleanupTimer)
    const promise = this.prepareReserved(reserved.entry, controller.signal)
    this.ledger.setPreparationPromise(reserved.entry, promise)
    try {
      return await promise
    } catch (error) {
      this.cleanupRequest(reserved.entry.requestId)
      throw error
    }
  }

  async capabilitiesFor(
    ownerId: number,
    args: { scope: CapabilityScope; client: AgentClient; refresh?: boolean }
  ): Promise<AgentCapabilityResponse> {
    if (!isAgentClient(args.client)) throw new Error('Agent launch client must be claude, codex, or agy')
    let cwd: ReviewedCwd
    let requestId: string | undefined
    const settings = await this.deps.settingsStore.get()
    if (args.scope.kind === 'settingsDefault') {
      cwd = await prepareReviewedCwd(undefined, settings.defaultCwd)
    } else {
      requestId = args.scope.launchRequestId
      let entry: LaunchLedgerEntry<SessionInfo>
      try {
        entry = this.ledger.requireOwned(requestId, ownerId)
      } catch (error) {
        if (this.requestOwners.get(requestId) === ownerId) this.cleanupRequest(requestId)
        throw error
      }
      if (!entry.preparation) throw new Error('Launch request is not prepared')
      if (entry.status !== 'prepared') throw new Error(`${LAUNCH_REQUEST_CLOSED}: launch request is no longer open for capability discovery`)
      cwd = this.reviewedCwds.get(requestId) ?? await prepareReviewedCwd(entry.preparation.context.cwd, null)
    }
    let claudeArgs: string[] | undefined
    if (args.client === 'claude' && settings.claudeArgs) {
      const normalized = normalizeLegacyClaudeArgs(settings.claudeArgs)
      if (normalized.reasonCodes.length === 0) claudeArgs = normalized.argv
    }
    const result = await this.deps.capabilityService.discover({
      client: args.client,
      cwd: cwd.path,
      contextGeneration: this.capabilityContext(settings, args.client),
      claudeArgs,
      refresh: args.refresh,
      signal: requestId ? this.abortControllers.get(requestId)?.signal : undefined
    })
    if (requestId) {
      const byClient = this.capabilities.get(requestId) ?? new Map<AgentClient, AgentCapabilityResponse>()
      byClient.set(args.client, result)
      this.capabilities.set(requestId, byClient)
    }
    return result
  }

  async commit(ownerId: number, args: AgentLaunchCommitArgs): Promise<AgentLaunchCommitResult<SessionInfo>> {
    if (!isAgentClient(args.client)) throw new Error('Agent launch client must be claude, codex, or agy')
    // reserveCommit freezes the payload and moves to pending synchronously
    // before commitWork reaches its first await.
    const reserved = this.ledger.reserveCommit(args.launchRequestId, ownerId, { ...args, view: undefined })
    this.stopCleanupTimer(args.launchRequestId)
    if (reserved.stored) return reserved.stored
    if (reserved.joined) return reserved.joined
    const promise = this.commitWork(reserved.entry, args)
    this.ledger.setCommitPromise(reserved.entry, promise)
    return promise
  }

  result(ownerId: number, launchRequestId: string): AgentLaunchRequestResult<SessionInfo> {
    return this.ledger.result(launchRequestId, ownerId)
  }

  cancel(ownerId: number, launchRequestId: string): boolean {
    const cancelled = this.ledger.cancel(launchRequestId, ownerId)
    if (cancelled) this.cleanupRequest(launchRequestId)
    return cancelled
  }

  cancelOwner(ownerId: number): void {
    for (const requestId of this.ledger.cancelOwner(ownerId)) this.cleanupRequest(requestId)
  }

  markSessionRemoved(sessionId: string): void {
    for (const requestId of this.ledger.markSessionRemoved(sessionId)) this.cleanupRequest(requestId)
  }

  async retryDefaultsSave(
    ownerId: number,
    args: { launchRequestId: string; expectedSettingsRevision: number }
  ): Promise<{ status: 'saved'; settingsRevision: number }> {
    const entry = this.ledger.requireOwned(args.launchRequestId, ownerId)
    if (entry.result?.kind !== 'created') throw new Error('Defaults can be retried only for a created launch')
    const sessionId = entry.result.session.id
    const retry = this.saveRetries.get(args.launchRequestId)
    if (!retry || retry.expectedSettingsRevision !== args.expectedSettingsRevision) {
      throw new Error('Defaults-save retry is stale')
    }
    const current = await this.deps.settingsStore.get()
    if (fingerprint(current.agentLaunch.defaults[retry.client]) !== fingerprint(retry.prior)) {
      throw new Error('Saved defaults for this client changed; correct them in Settings')
    }
    const saved = await this.deps.settingsStore.set({
      agentLaunch: { defaults: { [retry.client]: retry.desired } }
    })
    this.saveRetries.delete(args.launchRequestId)
    this.cleanupRequest(args.launchRequestId)
    this.deps.sessionRegistry.setLaunchDefaultsSave(sessionId, {
      status: 'saved', settingsRevision: saved.settingsRevision
    })
    return { status: 'saved', settingsRevision: saved.settingsRevision }
  }

  private async prepareReserved(entry: LaunchLedgerEntry<SessionInfo>, signal: AbortSignal): Promise<AgentLaunchPreparation> {
    const settings = await this.deps.settingsStore.get()
    const context = await this.resolveContext(entry.source, settings)
    const cwd = await prepareReviewedCwd(context.cwd, null)
    context.cwd = cwd.path
    this.reviewedCwds.set(entry.requestId, cwd)
    const contextGeneration = this.contextGeneration(cwd, settings)
    const [claude, codex, agy] = await Promise.all([
      this.deps.capabilityService.availability('claude', cwd.path, signal),
      this.deps.capabilityService.availability('codex', cwd.path, signal),
      this.deps.capabilityService.availability('agy', cwd.path, signal)
    ])
    if (signal.aborted) throw new Error('Launch preparation was cancelled')
    const availability = { claude, codex, agy }
    for (const client of AGENT_CLIENTS) {
      const reason = whyNotClient(client, context.clients)
      if (reason) availability[client] = { available: false, reason }
    }
    return {
      launchRequestId: entry.requestId,
      context,
      contextGeneration,
      settingsRevision: settings.settingsRevision,
      launchSettings: settings.agentLaunch,
      launchSettingsIssue: settings.agentLaunchIssue,
      availability
    }
  }

  private async resolveContext(source: AgentLaunchPrepareArgs['source'], settings: Settings): Promise<ReviewedLaunchContext> {
    if (source.kind === 'new') {
      validateAgentRoleIntent(source.agentType, source.intent)
      if (source.client !== undefined && !isAgentClient(source.client)) throw new Error('Agent launch client must be claude, codex, or agy')
      const cwd = await prepareReviewedCwd(source.cwd, settings.defaultCwd)
      return {
        agentType: source.agentType,
        intent: structuredClone(source.intent),
        cwd: cwd.path,
        attachment: source.attachment ? { ...source.attachment } : undefined,
        clients: await this.clientsFor(source.agentType),
        chosenClient: source.client,
        givenName: source.name
      }
    }
    const original = (await this.deps.sessionRegistry.list()).find((session) => session.id === source.sessionId)
    if (!original) throw new Error('Restart source session no longer exists')
    if (original.hold !== 'app') throw new Error('Only an agent that the app holds can be restarted')
    const metadata = original.launchMetadata
    // The list shows what the record says by now, and the first request fits only the job it was started with.
    const agentType = metadata?.agentType ?? original.agentType
    if (!isAgentJob(agentType)) throw new Error('Shell Restart does not use agent launch preparation')
    const intent = metadata?.initialIntent ?? legacyInitialIntent(agentType, original.stagedCommand)
    return {
      agentType,
      intent,
      cwd: original.cwd,
      attachment: metadata ? metadata.attachment : original.attachment,
      clients: await this.clientsFor(agentType),
      restartSourceSessionId: original.id,
      originalClient: metadata?.client ?? 'claude',
      originalChoices: metadata ? cloneAgentChoices(metadata.choices) : undefined,
      legacyChoicesMissing: !metadata,
      legacyTaskMissing: !metadata && !original.stagedCommand,
      givenName: original.nameWithout === null ? undefined : original.name
    }
  }

  private async clientsFor(agentType: NonShellAgentType): Promise<AgentClient[] | undefined> {
    return clientsFor(agentType, agentType === 'index' && (await this.deps.hasAgyIndexSkill?.() ?? false))
  }

  private async commitWork(
    entry: LaunchLedgerEntry<SessionInfo>,
    args: AgentLaunchCommitArgs
  ): Promise<AgentLaunchCommitResult<SessionInfo>> {
    let settings: Settings | undefined
    let session: SessionInfo | undefined
    try {
      const preparation = entry.preparation
      const reviewedCwd = this.reviewedCwds.get(entry.requestId)
      if (!preparation || !reviewedCwd) throw new Error('Launch preparation expired')
      settings = await this.deps.settingsStore.get()
      if (!isClientEnabled(settings.agentLaunch, args.client)) throw new Error('Selected client is no longer enabled')
      const whyNot = whyNotClient(args.client, preparation.context.clients)
      if (whyNot) throw new Error(whyNot)
      const availability = await this.deps.capabilityService.availability(args.client, reviewedCwd.path)
      if (!availability.available || !availability.executablePath) throw new Error(availability.reason ?? 'Client unavailable')
      const preparedAvailability = preparation.availability[args.client]
      if (
        preparedAvailability.executablePath !== availability.executablePath ||
        preparedAvailability.version !== availability.version
      ) throw new Error('Client executable changed; review the launch again')
      // The capability reference is compared with identity derived from the
      // current settings snapshot, not the frozen prepare-time generation.
      this.validateCapability(entry.requestId, args, this.capabilityContext(settings, args.client), availability)
      const command = buildAgentLaunchCommand({
        client: args.client,
        choices: args.choices,
        intent: preparation.context.intent,
        claudeArgs: args.client === 'claude' ? settings.claudeArgs : undefined,
        allowLeadingHyphenOperand: availability.version !== undefined &&
          VERIFIED_OPERAND_BOUNDARY[args.client].includes(availability.version)
      })
      const metadata: AgentLaunchMetadata = {
        schemaVersion: 1,
        requestId: entry.requestId,
        client: args.client,
        executableVersion: availability.version,
        choices: cloneAgentChoices(args.choices),
        initialIntent: structuredClone(preparation.context.intent),
        initialPrompt: command.prompt,
        cwd: reviewedCwd.path,
        attachment: preparation.context.attachment,
        agentType: preparation.context.agentType,
        restartSourceSessionId: preparation.context.restartSourceSessionId
      }
      session = await this.deps.sessionRegistry.createAgentSession({
        agentType: preparation.context.agentType,
        attachment: preparation.context.attachment,
        cwd: reviewedCwd.path,
        executable: availability.executablePath,
        argv: command.argv,
        launchMetadata: metadata,
        name: args.name?.trim() || undefined,
        view: args.view && isSize(args.view.cols, args.view.rows) ? args.view : undefined,
        beforeSpawn: async () => {
          // SessionRegistry runs this after its own awaited settings read and
          // immediately before the synchronous PTY creation call.
          if (preparation.context.restartSourceSessionId) {
            const stillExists = (await this.deps.sessionRegistry.list()).some(
              (candidate) => candidate.id === preparation.context.restartSourceSessionId
            )
            if (!stillExists) throw new Error('Restart source session was removed')
          }
          await revalidateReviewedCwd(reviewedCwd)
        }
      })
      this.ledger.markSessionCreated(entry.requestId, session.id)
    } catch (error) {
      this.cleanupRequest(entry.requestId)
      return {
        kind: 'preProcessFailed', launchRequestId: entry.requestId, code: 'LAUNCH_REJECTED',
        message: error instanceof Error ? error.message : String(error)
      }
    }

    // The process boundary has completed. Preference and projection failures
    // must never be reported as a pre-process failure that encourages a
    // duplicate spawn.
    const defaultsSave = await this.saveDefaults(entry.requestId, args, settings)
    try {
      this.deps.sessionRegistry.setLaunchDefaultsSave(session.id, defaultsSave)
    } catch {
      // The registered session and ledger result remain recoverable. This
      // optional projection update cannot roll process creation back.
    }
    this.cleanupRequest(entry.requestId, defaultsSave.status === 'failed')
    return {
      kind: 'created',
      launchRequestId: entry.requestId,
      session: { ...session, defaultsSave },
      defaultsSave
    }
  }

  private validateCapability(
    requestId: string,
    args: AgentLaunchCommitArgs,
    contextGeneration: string,
    availability: { executablePath?: string; version?: string }
  ): void {
    const explicit = args.choices.model.kind === 'explicit' || args.choices.effort.kind === 'explicit'
    if (!explicit) return
    const capability = this.capabilities.get(requestId)?.get(args.client)
    if (!capability || capability.capabilityRef !== args.capabilityRef || capability.contextGeneration !== contextGeneration) {
      throw new Error('Explicit choices require matching capability evidence')
    }
    // Saved evidence has no age limit; a changed CLI is what invalidates it.
    if (capability.executablePath !== availability.executablePath || capability.version !== availability.version) {
      throw new Error('Client changed since its models were checked; refresh capabilities')
    }
    const modelChoice = args.choices.model
    const model = modelChoice.kind === 'explicit'
      ? capability.models.find((candidate) => candidate.id === modelChoice.value)
      : capability.models.find((candidate) => candidate.id === capability.defaultModel)
    if (!model) throw new Error('Selected model is unavailable')
    if (args.choices.effort.kind === 'explicit' && !model.efforts.includes(args.choices.effort.value)) {
      throw new Error('Selected effort is unavailable for this model')
    }
  }

  private async saveDefaults(requestId: string, args: AgentLaunchCommitArgs, before: Settings) {
    if (!args.saveDefaults) return { status: 'notRequested' as const }
    const desired = cloneAgentChoices(args.choices)
    const prior = cloneAgentChoices(before.agentLaunch.defaults[args.client])
    try {
      const saved = await this.deps.settingsStore.set({ agentLaunch: { defaults: { [args.client]: desired } } })
      return { status: 'saved' as const, settingsRevision: saved.settingsRevision }
    } catch (error) {
      this.saveRetries.set(requestId, {
        client: args.client, desired, prior, expectedSettingsRevision: before.settingsRevision
      })
      return {
        status: 'failed' as const,
        message: error instanceof Error ? error.message : String(error),
        expectedSettingsRevision: before.settingsRevision
      }
    }
  }

  private capabilityContext(settings: Settings, client: AgentClient): string {
    return fingerprint({ client, claudeArgs: client === 'claude' ? settings.claudeArgs : '' })
  }

  private contextGeneration(cwd: ReviewedCwd, settings: Settings): string {
    return fingerprint({ cwd, settingsRevision: settings.settingsRevision, claudeArgs: settings.claudeArgs })
  }

  private cleanupRequest(requestId: string, keepSaveRetry = false): void {
    this.abortControllers.get(requestId)?.abort()
    this.abortControllers.delete(requestId)
    this.requestOwners.delete(requestId)
    this.stopCleanupTimer(requestId)
    this.reviewedCwds.delete(requestId)
    this.capabilities.delete(requestId)
    if (!keepSaveRetry) this.saveRetries.delete(requestId)
  }

  private stopCleanupTimer(requestId: string): void {
    clearTimeout(this.cleanupTimers.get(requestId))
    this.cleanupTimers.delete(requestId)
  }
}
