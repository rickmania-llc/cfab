/** Agent launch types and pure helpers, shared by every process: no Electron or native dependencies. */

export type AgentClient = 'claude' | 'codex' | 'agy'
export const AGENT_CLIENTS = ['claude', 'codex', 'agy'] as const satisfies readonly AgentClient[]
export const AGENT_CLIENT_LABELS: Record<AgentClient, string> = {
  claude: 'Claude',
  codex: 'Codex',
  agy: 'Antigravity'
}
export type EnabledAgentClients = AgentClient | 'both' | 'all'

export type LaunchChoice =
  | { kind: 'cliDefault' }
  | { kind: 'explicit'; value: string }

export interface AgentChoices {
  model: LaunchChoice
  effort: LaunchChoice
}

/** The commands of CFAB that can be a first request. */
export type WorkflowName = 'planner' | 'knowledge' | 'factory' | 'review' | 'index' | 'backlog'

export type InitialIntent =
  | { kind: 'workflow'; workflow: WorkflowName; taskSuffix: string }
  | { kind: 'literal'; text: string }
  | { kind: 'none' }

/** The jobs of a bot. */
export type NonShellAgentType = Exclude<WorkflowName, 'backlog'>

const WORKFLOWS = new Set<WorkflowName>(['planner', 'knowledge', 'factory', 'review', 'index', 'backlog'])

/** A backlog is checked and compared by the reviewer; every other workflow is a job of its own. */
export function jobOfWorkflow(workflow: WorkflowName): NonShellAgentType {
  return workflow === 'backlog' ? 'review' : workflow
}

export function isAgentJob(value: unknown): value is NonShellAgentType {
  return isWorkflowName(value) && jobOfWorkflow(value) === value
}

export function isWorkflowName(value: unknown): value is WorkflowName {
  return typeof value === 'string' && WORKFLOWS.has(value as WorkflowName)
}

export function validateInitialIntent(intent: unknown): asserts intent is InitialIntent {
  if (!intent || typeof intent !== 'object') throw new Error('Initial intent is required')
  const value = intent as Partial<InitialIntent>
  if (value.kind === 'none') return
  if (value.kind === 'literal') {
    if (typeof value.text !== 'string') throw new Error('Literal launch intent requires text')
    if (value.text.includes('\0') || new TextEncoder().encode(value.text).byteLength > 65_536) {
      throw new Error('Literal launch intent must be at most 64 KiB and cannot contain NUL')
    }
    return
  }
  if (value.kind === 'workflow') {
    if (!isWorkflowName(value.workflow) || typeof value.taskSuffix !== 'string') {
      throw new Error('Workflow launch intent is invalid')
    }
    if (value.taskSuffix.includes('\0') || new TextEncoder().encode(value.taskSuffix).byteLength > 65_536) {
      throw new Error('Workflow task suffix must be at most 64 KiB and cannot contain NUL')
    }
    return
  }
  throw new Error('Initial intent kind is invalid')
}

export function validateAgentRoleIntent(agentType: unknown, intent: unknown): asserts agentType is NonShellAgentType {
  if (!isAgentJob(agentType)) throw new Error('Agent launch requires a non-shell role')
  validateInitialIntent(intent)
  if (intent.kind === 'workflow' && jobOfWorkflow(intent.workflow) !== agentType) {
    throw new Error(`Workflow ${intent.workflow} does not match agent role ${agentType}`)
  }
}

export function workflowIntent(workflow: WorkflowName, taskSuffix = ''): InitialIntent {
  return { kind: 'workflow', workflow, taskSuffix }
}

export function renderInitialPrompt(client: AgentClient, intent: InitialIntent): string | undefined {
  if (intent.kind === 'none') return undefined
  const prompt = intent.kind === 'literal'
    ? intent.text
    : `${client === 'codex' ? '$' : '/'}cfab-${intent.workflow}${intent.taskSuffix}`
  if (prompt.includes('\0') || new TextEncoder().encode(prompt).byteLength > 65_536) {
    throw new Error('Initial request must be at most 64 KiB and cannot contain NUL')
  }
  return prompt
}

/** For records with no `initialIntent`: only an exact leading `/cfab-<workflow>` token of the role counts. */
export function legacyInitialIntent(agentType: NonShellAgentType, stagedCommand?: string): InitialIntent {
  if (!stagedCommand) return { kind: 'workflow', workflow: agentType, taskSuffix: '' }
  const workflow = /^\/cfab-([a-z]+)(?=\s|$)/.exec(stagedCommand)?.[1]
  return isWorkflowName(workflow) && jobOfWorkflow(workflow) === agentType
    ? { kind: 'workflow', workflow, taskSuffix: stagedCommand.slice(`/cfab-${workflow}`.length) }
    : { kind: 'literal', text: stagedCommand }
}

export interface AgentLaunchSettings {
  schemaVersion: 1
  enabledClients: EnabledAgentClients
  preferredClient: AgentClient
  defaults: Record<AgentClient, AgentChoices>
}

export interface AgentLaunchSettingsPatch {
  enabledClients?: EnabledAgentClients
  preferredClient?: AgentClient
  defaults?: Partial<Record<AgentClient, Partial<AgentChoices>>>
}

export type CapabilityScope =
  | { kind: 'launchRequest'; launchRequestId: string }
  | { kind: 'settingsDefault' }

export interface AgentModelCapability {
  id: string
  label: string
  efforts: string[]
  isDefault?: boolean
}

export interface AgentCapabilityResponse {
  capabilityRef: string
  client: AgentClient
  executablePath: string
  version: string
  contextGeneration: string
  discoveredAt: number
  source: 'claude-local-model' | 'codex-app-server' | 'agy-cli-models'
  models: AgentModelCapability[]
  defaultModel?: string
  ageMs: number
  limitations: string[]
  status: 'available' | 'unverified' | 'unavailable'
  /** There when no new list came: the version the older one is from, and the reason in one line. */
  lastKnown?: { version: string; why: string }
}

export interface AgentLaunchAttachment {
  type: 'epic' | 'quest' | 'feature' | 'project' | 'roadmap'
  ref: string
}

export type AgentLaunchSource =
  | {
      kind: 'new'
      agentType: NonShellAgentType
      intent: InitialIntent
      cwd?: string
      attachment?: AgentLaunchAttachment
      /** The agent that was chosen before the dialog. */
      client?: AgentClient
      /** A name to begin with, which the user can change. */
      name?: string
    }
  | { kind: 'restart'; sessionId: string }

export interface AgentLaunchPrepareArgs {
  flowId: string
  source: AgentLaunchSource
}

export interface ReviewedLaunchContext {
  agentType: NonShellAgentType
  intent: InitialIntent
  cwd: string
  attachment?: AgentLaunchAttachment
  restartSourceSessionId?: string
  originalClient?: AgentClient
  originalChoices?: AgentChoices
  legacyChoicesMissing?: boolean
  legacyTaskMissing?: boolean
  /** The agents that can do this job; missing when each of them can. */
  clients?: AgentClient[]
  /** The agent that was chosen before the dialog. */
  chosenClient?: AgentClient
  /** The name to begin with: that of the session that is started again, or one for this work. */
  givenName?: string
}

export interface AgentClientAvailability {
  available: boolean
  executablePath?: string
  version?: string
  reason?: string
}

export interface AgentLaunchPreparation {
  launchRequestId: string
  context: ReviewedLaunchContext
  contextGeneration: string
  settingsRevision: number
  launchSettings: AgentLaunchSettings
  /** Set when stored launch settings were malformed and defaults are in use. */
  launchSettingsIssue?: string
  availability: Record<AgentClient, AgentClientAvailability>
}

export interface AgentLaunchCommitArgs {
  launchRequestId: string
  client: AgentClient
  choices: AgentChoices
  capabilityRef?: string
  saveDefaults: boolean
  /** The name for the bot; empty or missing for the one CFAB makes. */
  name?: string
  /** The likely view that will show it; no choice, so it is not compared with an earlier commit. */
  view?: import('./ipc').SessionViewArgs
}

export type DefaultsSaveResult =
  | { status: 'notRequested' }
  | { status: 'saved'; settingsRevision: number }
  | { status: 'failed'; message: string; expectedSettingsRevision: number }

export interface AgentLaunchMetadata {
  schemaVersion: 1
  requestId: string
  client: AgentClient
  executableVersion?: string
  choices: AgentChoices
  initialIntent: InitialIntent
  initialPrompt?: string
  cwd: string
  attachment?: AgentLaunchAttachment
  /** What it was started as; the agent's own record can name another job later. */
  agentType?: WorkflowName
  restartSourceSessionId?: string
}

export type AgentLaunchStartupState =
  | { state: 'queued-at-launch'; at: number; reasonCode: 'positional-prompt' }
  | { state: 'awaiting-client-setup'; at: number; reasonCode: string }
  | { state: 'delivery-unknown'; at: number; reasonCode: string }
  | { state: 'exited-unconfirmed'; at: number; reasonCode: string; exitCode: number }

export type AgentLaunchCommitResult<Session> =
  | { kind: 'preProcessFailed'; launchRequestId: string; code: string; message: string }
  | {
      kind: 'created'
      launchRequestId: string
      session: Session
      defaultsSave: DefaultsSaveResult
    }

export type AgentLaunchRequestResult<Session> =
  | { kind: 'preparing' | 'prepared' | 'pending'; launchRequestId: string }
  | AgentLaunchCommitResult<Session>
  | { kind: 'cancelled' | 'expired' | 'unknown'; launchRequestId: string }

/** Marks errors for a launch request that expired, was cancelled, or already ran; the modal re-prepares. */
export const LAUNCH_REQUEST_CLOSED = 'LAUNCH_REQUEST_CLOSED'

export function isLaunchRequestClosedError(error: unknown): boolean {
  return (error instanceof Error ? error.message : String(error)).includes(LAUNCH_REQUEST_CLOSED)
}

export const CLI_DEFAULT_CHOICE: LaunchChoice = Object.freeze({ kind: 'cliDefault' })

export const DEFAULT_AGENT_CHOICES: AgentChoices = Object.freeze({
  model: CLI_DEFAULT_CHOICE,
  effort: CLI_DEFAULT_CHOICE
})

export const DEFAULT_AGENT_LAUNCH_SETTINGS: AgentLaunchSettings = Object.freeze({
  schemaVersion: 1,
  enabledClients: 'claude',
  preferredClient: 'claude',
  defaults: Object.freeze({
    claude: DEFAULT_AGENT_CHOICES,
    codex: DEFAULT_AGENT_CHOICES,
    agy: DEFAULT_AGENT_CHOICES
  })
})

export function isAgentClient(value: unknown): value is AgentClient {
  return value === 'claude' || value === 'codex' || value === 'agy'
}

export function isEnabledAgentClients(value: unknown): value is EnabledAgentClients {
  return isAgentClient(value) || value === 'both' || value === 'all'
}

export function enabledClientList(settings: Pick<AgentLaunchSettings, 'enabledClients'>): readonly AgentClient[] {
  if (settings.enabledClients === 'all') return AGENT_CLIENTS
  if (settings.enabledClients === 'both') return ['claude', 'codex']
  return [settings.enabledClients]
}

export function hasMultipleEnabledClients(settings: Pick<AgentLaunchSettings, 'enabledClients'>): boolean {
  return enabledClientList(settings).length > 1
}

export function isLaunchChoice(value: unknown): value is LaunchChoice {
  if (!value || typeof value !== 'object') return false
  const choice = value as Partial<LaunchChoice>
  if (choice.kind === 'cliDefault') return true
  return choice.kind === 'explicit' && typeof choice.value === 'string' && choice.value.length > 0
}

export function cloneLaunchChoice(choice: LaunchChoice): LaunchChoice {
  return choice.kind === 'cliDefault' ? { kind: 'cliDefault' } : { kind: 'explicit', value: choice.value }
}

export function cloneAgentChoices(choices: AgentChoices): AgentChoices {
  return { model: cloneLaunchChoice(choices.model), effort: cloneLaunchChoice(choices.effort) }
}

export function cloneAgentLaunchSettings(settings: AgentLaunchSettings): AgentLaunchSettings {
  return {
    schemaVersion: 1,
    enabledClients: settings.enabledClients,
    preferredClient: settings.preferredClient,
    defaults: {
      claude: cloneAgentChoices(settings.defaults.claude),
      codex: cloneAgentChoices(settings.defaults.codex),
      agy: cloneAgentChoices(settings.defaults.agy)
    }
  }
}

export function initialClientFor(settings: AgentLaunchSettings, clients?: readonly AgentClient[]): AgentClient {
  const offered = offeredClients(settings, clients)
  if (offered.length === 0) return initialClientFor(settings)
  return offered.includes(settings.preferredClient) ? settings.preferredClient : offered[0]
}

/** The enabled agents that can do the job. */
export function offeredClients(settings: Pick<AgentLaunchSettings, 'enabledClients'>, clients?: readonly AgentClient[]): readonly AgentClient[] {
  return enabledClientList(settings).filter((client) => !clients || clients.includes(client))
}

/** Codex has no skill for the first index; Antigravity has one where its plugin was set up with it. */
export function clientsFor(job: WorkflowName, hasAgyIndexSkill: boolean): AgentClient[] | undefined {
  if (job !== 'index') return undefined
  return hasAgyIndexSkill ? ['claude', 'agy'] : ['claude']
}

export function whyNotClient(client: AgentClient, clients: readonly AgentClient[] | undefined): string | null {
  return clients && !clients.includes(client) ? `${AGENT_CLIENT_LABELS[client]} has no skill for the first index of a project` : null
}

export function isClientEnabled(settings: AgentLaunchSettings, client: AgentClient): boolean {
  return enabledClientList(settings).includes(client)
}

export function mergeAgentLaunchSettings(
  current: AgentLaunchSettings,
  patch: AgentLaunchSettingsPatch | undefined
): AgentLaunchSettings {
  if (!patch) return cloneAgentLaunchSettings(current)
  if (patch.enabledClients !== undefined && !isEnabledAgentClients(patch.enabledClients)) {
    throw new Error('settings.agentLaunch.enabledClients must be claude, codex, agy, both, or all')
  }
  if (patch.preferredClient !== undefined && !isAgentClient(patch.preferredClient)) {
    throw new Error('settings.agentLaunch.preferredClient must be claude, codex, or agy')
  }

  const defaults = {
    claude: cloneAgentChoices(current.defaults.claude),
    codex: cloneAgentChoices(current.defaults.codex),
    agy: cloneAgentChoices(current.defaults.agy)
  }
  for (const client of AGENT_CLIENTS) {
    const clientPatch = patch.defaults?.[client]
    if (!clientPatch) continue
    if (clientPatch.model !== undefined) {
      if (!isLaunchChoice(clientPatch.model)) throw new Error(`settings.agentLaunch.defaults.${client}.model is invalid`)
      defaults[client].model = cloneLaunchChoice(clientPatch.model)
    }
    if (clientPatch.effort !== undefined) {
      if (!isLaunchChoice(clientPatch.effort)) throw new Error(`settings.agentLaunch.defaults.${client}.effort is invalid`)
      defaults[client].effort = cloneLaunchChoice(clientPatch.effort)
    }
  }

  return {
    schemaVersion: 1,
    enabledClients: patch.enabledClients ?? current.enabledClients,
    // The preference survives while only one client is enabled.
    preferredClient: patch.preferredClient ?? current.preferredClient,
    defaults
  }
}

export function normalizeAgentLaunchSettings(value: unknown): AgentLaunchSettings {
  // Only a missing value gets the defaults. A malformed one throws, so it never reaches the choice of executable
  // or its arguments.
  if (value === undefined) return cloneAgentLaunchSettings(DEFAULT_AGENT_LAUNCH_SETTINGS)
  if (!value || typeof value !== 'object') throw new Error('settings.agentLaunch must be an object')
  const parsed = value as Partial<AgentLaunchSettings>
  if (parsed.schemaVersion !== 1) throw new Error('settings.agentLaunch.schemaVersion must be 1')
  if (!isEnabledAgentClients(parsed.enabledClients)) {
    throw new Error('settings.agentLaunch.enabledClients must be claude, codex, agy, both, or all')
  }
  if (!isAgentClient(parsed.preferredClient)) {
    throw new Error('settings.agentLaunch.preferredClient must be claude, codex, or agy')
  }
  if (!parsed.defaults || typeof parsed.defaults !== 'object') {
    throw new Error('settings.agentLaunch.defaults must contain client choices')
  }
  const defaults = {} as Record<AgentClient, AgentChoices>
  for (const client of AGENT_CLIENTS) {
    const choices = parsed.defaults?.[client]
    if (choices === undefined && client === 'agy') {
      // Settings saved before agy existed have no entry for it.
      defaults.agy = cloneAgentChoices(DEFAULT_AGENT_CHOICES)
      continue
    }
    if (!choices || typeof choices !== 'object') {
      throw new Error(`settings.agentLaunch.defaults.${client} must be an object`)
    }
    if (!isLaunchChoice(choices.model)) {
      throw new Error(`settings.agentLaunch.defaults.${client}.model is invalid`)
    }
    if (!isLaunchChoice(choices.effort)) {
      throw new Error(`settings.agentLaunch.defaults.${client}.effort is invalid`)
    }
    defaults[client] = {
      model: cloneLaunchChoice(choices.model),
      effort: cloneLaunchChoice(choices.effort)
    }
  }
  return {
    schemaVersion: 1,
    enabledClients: parsed.enabledClients,
    preferredClient: parsed.preferredClient,
    defaults
  }
}
