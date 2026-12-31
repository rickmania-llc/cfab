import type {
  AgentCapabilityResponse,
  AgentChoices,
  AgentClient,
  AgentLaunchPreparation,
  LaunchChoice,
  NonShellAgentType
} from './agentLaunch'
import { cloneAgentChoices, initialClientFor, offeredClients } from './agentLaunch'
import { CLIENT_NAMES } from './bots/botText'

export interface AgentLaunchFormState {
  client: AgentClient
  choices: AgentChoices
  saveDefaults: boolean
  capability?: AgentCapabilityResponse
  loadingCapabilities: boolean
  error?: string
  committing: boolean
  /** The name for the bot; empty or missing for the one CFAB makes. */
  name?: string
  requiresLegacyChoiceConfirmation: boolean
  needsNewPreparation: boolean
}

export function initialAgentLaunchForm(preparation: AgentLaunchPreparation): AgentLaunchFormState {
  const original = preparation.context.originalClient
  const { chosenClient: chosen, clients } = preparation.context
  const isOffered = chosen && offeredClients(preparation.launchSettings, clients).includes(chosen)
  const client = original ?? (isOffered ? chosen : initialClientFor(preparation.launchSettings, clients))
  const choices = preparation.context.originalChoices
    ? cloneAgentChoices(preparation.context.originalChoices)
    : cloneAgentChoices(preparation.launchSettings.defaults[client])
  return {
    client,
    choices: preparation.context.legacyChoicesMissing
      ? { model: { kind: 'cliDefault' }, effort: { kind: 'cliDefault' } }
      : choices,
    saveDefaults: false,
    loadingCapabilities: true,
    committing: false,
    name: preparation.context.givenName ?? '',
    requiresLegacyChoiceConfirmation: Boolean(preparation.context.legacyChoicesMissing),
    needsNewPreparation: false
  }
}

export function switchAgentClient(
  state: AgentLaunchFormState,
  client: AgentClient,
  preparation: AgentLaunchPreparation
): AgentLaunchFormState {
  return {
    ...state,
    client,
    choices: cloneAgentChoices(preparation.launchSettings.defaults[client]),
    capability: undefined,
    loadingCapabilities: true,
    error: undefined,
    requiresLegacyChoiceConfirmation: false
  }
}

/** The form after its launch was prepared once more: what the user chose stays. */
export function preparedAgain(state: AgentLaunchFormState, notice?: string): AgentLaunchFormState {
  return { ...state, committing: false, needsNewPreparation: false, loadingCapabilities: true, capability: undefined, error: notice }
}

export function choiceFromValue(value: string): LaunchChoice {
  return value === '' ? { kind: 'cliDefault' } : { kind: 'explicit', value }
}

export function agentLaunchDialogKeyAction(input: {
  key: string
  composing: boolean
  committing: boolean
  canSubmit: boolean
  interactiveTarget: boolean
  /** Enter in a text field for one line sends the form. */
  isNameField?: boolean
}): 'cancel' | 'submit' | 'none' {
  if (input.composing || input.committing) return 'none'
  // A page-level Escape on a SELECT means its popup is closed: Chromium
  // routes keys for an open native popup to the popup, not the document.
  if (input.key === 'Escape') return 'cancel'
  if (input.key === 'Enter' && input.canSubmit && (!input.interactiveTarget || input.isNameField)) return 'submit'
  return 'none'
}

export function canSubmitAgentLaunch(state: AgentLaunchFormState, preparation: AgentLaunchPreparation): boolean {
  if (
    state.committing ||
    state.requiresLegacyChoiceConfirmation ||
    !preparation.availability[state.client].available
  ) return false
  if (state.choices.model.kind === 'cliDefault' && state.choices.effort.kind === 'cliDefault') return true
  if (!state.capability || state.capability.status !== 'available') return false
  const modelChoice = state.choices.model
  const model = modelChoice.kind === 'explicit'
    ? state.capability.models.find((candidate) => candidate.id === modelChoice.value)
    : state.capability.models.find((candidate) => candidate.id === state.capability?.defaultModel)
  if (!model) return false
  return state.choices.effort.kind === 'cliDefault' || model.efforts.includes(state.choices.effort.value)
}

export function formatCapabilityAge(ageMs: number): string {
  const minutes = Math.floor(ageMs / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return `${hours} h ago`
  return `${Math.floor(hours / 24)} days ago`
}

/** Electron prefixes invoke errors with the channel name; users only need the cause. */
export function launchErrorText(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error)
  return message.replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '')
}

export interface CapabilityWords {
  line?: string
  /** For the tooltip of the line. */
  why?: string
  button: string
}

/** What a window says about the models that came, and about those that did not. */
export function capabilityWords(client: AgentClient, capability?: Pick<AgentCapabilityResponse, 'lastKnown'>, error?: string): CapabilityWords {
  const last = capability?.lastKnown
  if (last) {
    return {
      line: `${CLIENT_NAMES[client]} did not say which models it has. This is the list of version ${last.version}.`,
      why: last.why,
      button: 'Try again'
    }
  }
  if (!capability && error) return { line: error, button: 'Try again' }
  return { button: 'Refresh capabilities' }
}

export function factorySettingsNote(work: NonShellAgentType): string | undefined {
  return work === 'factory'
    ? "This is for the bot's own session. The factory's agents take their effort, and a model where one is set, from the factory's settings."
    : undefined
}
