// The Settings dialog's form model: pure conversions between Settings, the editable form, the save patch and the
// Project roots state that lives outside Settings.
import type {
  AgentClient,
  EnabledAgentClients,
  NotificationPolicyMode,
  Settings,
  SettingsPatch
} from '../../../shared/ipc'
import { AGENT_CLIENTS } from '../../../shared/agentLaunch'
import {
  isFontSizeInRange,
  TERMINAL_FONT_SIZE_RANGE,
  UI_FONT_SIZE_RANGE,
  validateFontFamily,
  type Appearance,
  type AppearancePatch
} from '../../../shared/appearance'
import { isThemeSlug } from '../../../shared/themes'
import type { ConfigShowResult } from '../../../shared/types/cli'

/** Local editable form shape -- a flattened subset of `Settings` (promptPatterns is intentionally NOT exposed here; out of this requirement's named field set). */
export interface SettingsFormState {
  cfabDirOverride: string
  notificationPolicyMode: NotificationPolicyMode
  idleMs: string
  notifyAfterMs: string
  scrollbackRingSize: string
  claudeArgs: string
  defaultCwd: string
  enabledClients: EnabledAgentClients
  preferredClient: AgentClient
  claudeModel: string
  claudeEffort: string
  codexModel: string
  codexEffort: string
  agyModel: string
  agyEffort: string
  claudeArgsMigration: Settings['claudeArgsMigration']
  agentLaunchIssue?: string
  theme: string
  /** `''` means the built-in stack. */
  uiFontFamily: string
  /** `''` means the built-in stack. */
  monoFontFamily: string
  uiFontSize: string
  terminalFontSize: string
  usageClaude: boolean
  usageAgy: boolean
  /** IDs, one in each line: one text, so that a change is seen by comparing. */
  usageHidden: string
}

export type SettingsFormErrors = Partial<Record<keyof SettingsFormState, string>>

export const APPEARANCE_FORM_FIELDS = [
  'theme',
  'uiFontFamily',
  'monoFontFamily',
  'uiFontSize',
  'terminalFontSize'
] as const satisfies readonly (keyof SettingsFormState)[]

const NUMBER_FIELDS_MESSAGE = 'Thresholds and scrollback ring size must be numbers.'

function choiceValue(choice: Settings['agentLaunch']['defaults']['claude']['model']): string {
  return choice.kind === 'explicit' ? choice.value : ''
}

/** Trims family input; empty means the built-in stack (`null`), since the store refuses untrimmed values. */
export function normalizeFamilyInput(value: string): string | null {
  const trimmed = value.trim()
  return trimmed === '' ? null : trimmed
}

function fontSizeInput(value: string): number {
  return value.trim() === '' ? Number.NaN : Number(value)
}

export function toForm(settings: Settings): SettingsFormState {
  return {
    cfabDirOverride: settings.cfabDirOverride ?? '',
    notificationPolicyMode: settings.notificationPolicy.mode,
    idleMs: String(settings.waitingDetectionThresholds.idleMs),
    notifyAfterMs: String(settings.waitingDetectionThresholds.notifyAfterMs),
    scrollbackRingSize: String(settings.scrollbackRingSize),
    claudeArgs: settings.claudeArgs,
    defaultCwd: settings.defaultCwd ?? '',
    enabledClients: settings.agentLaunch.enabledClients,
    preferredClient: settings.agentLaunch.preferredClient,
    claudeModel: choiceValue(settings.agentLaunch.defaults.claude.model),
    claudeEffort: choiceValue(settings.agentLaunch.defaults.claude.effort),
    codexModel: choiceValue(settings.agentLaunch.defaults.codex.model),
    codexEffort: choiceValue(settings.agentLaunch.defaults.codex.effort),
    agyModel: choiceValue(settings.agentLaunch.defaults.agy.model),
    agyEffort: choiceValue(settings.agentLaunch.defaults.agy.effort),
    claudeArgsMigration: settings.claudeArgsMigration,
    agentLaunchIssue: settings.agentLaunchIssue,
    theme: settings.appearance.theme,
    uiFontFamily: settings.appearance.uiFontFamily ?? '',
    monoFontFamily: settings.appearance.monoFontFamily ?? '',
    uiFontSize: String(settings.appearance.uiFontSize),
    terminalFontSize: String(settings.appearance.terminalFontSize),
    usageClaude: settings.usage.claude,
    usageAgy: settings.usage.agy,
    usageHidden: settings.usage.hidden.join('\n')
  }
}

export function hiddenLimits(field: string): string[] {
  return field === '' ? [] : field.split('\n')
}

export function withLimit(field: string, id: string, isShown: boolean): string {
  const others = hiddenLimits(field).filter((each) => each !== id)
  return (isShown ? others : [...others, id]).sort().join('\n')
}

export function buildSettingsPatch(form: SettingsFormState, initialForm: SettingsFormState): SettingsPatch {
  // Dirty-field patches prevent this window from overwriting a newer
  // value saved by another window while this dialog was open.
  const patch: SettingsPatch = {}
  if (form.cfabDirOverride !== initialForm.cfabDirOverride) {
    patch.cfabDirOverride = form.cfabDirOverride.trim() === '' ? null : form.cfabDirOverride.trim()
  }
  if (form.notificationPolicyMode !== initialForm.notificationPolicyMode) {
    patch.notificationPolicy = { mode: form.notificationPolicyMode }
  }
  const thresholdPatch: NonNullable<SettingsPatch['waitingDetectionThresholds']> = {}
  if (form.idleMs !== initialForm.idleMs) thresholdPatch.idleMs = Number(form.idleMs)
  if (form.notifyAfterMs !== initialForm.notifyAfterMs) thresholdPatch.notifyAfterMs = Number(form.notifyAfterMs)
  if (Object.keys(thresholdPatch).length > 0) patch.waitingDetectionThresholds = thresholdPatch
  if (form.scrollbackRingSize !== initialForm.scrollbackRingSize) patch.scrollbackRingSize = Number(form.scrollbackRingSize)
  if (form.claudeArgs !== initialForm.claudeArgs) patch.claudeArgs = form.claudeArgs
  if (form.defaultCwd !== initialForm.defaultCwd) {
    patch.defaultCwd = form.defaultCwd.trim() === '' ? null : form.defaultCwd.trim()
  }
  const agentLaunchPatch: NonNullable<SettingsPatch['agentLaunch']> = {}
  if (form.enabledClients !== initialForm.enabledClients) agentLaunchPatch.enabledClients = form.enabledClients
  if (form.preferredClient !== initialForm.preferredClient) agentLaunchPatch.preferredClient = form.preferredClient
  for (const client of AGENT_CLIENTS) {
    const modelKey = `${client}Model` as const
    const effortKey = `${client}Effort` as const
    const choices: NonNullable<NonNullable<SettingsPatch['agentLaunch']>['defaults']>['claude'] = {}
    if (form[modelKey] !== initialForm[modelKey]) {
      choices.model = form[modelKey] ? { kind: 'explicit', value: form[modelKey] } : { kind: 'cliDefault' }
    }
    if (form[effortKey] !== initialForm[effortKey]) {
      choices.effort = form[effortKey] ? { kind: 'explicit', value: form[effortKey] } : { kind: 'cliDefault' }
    }
    if (Object.keys(choices).length > 0) {
      agentLaunchPatch.defaults ??= {}
      agentLaunchPatch.defaults[client] = choices
    }
  }
  if (Object.keys(agentLaunchPatch).length > 0) patch.agentLaunch = agentLaunchPatch
  const appearancePatch: AppearancePatch = {}
  if (form.theme !== initialForm.theme && isThemeSlug(form.theme)) appearancePatch.theme = form.theme
  if (form.uiFontFamily !== initialForm.uiFontFamily) appearancePatch.uiFontFamily = normalizeFamilyInput(form.uiFontFamily)
  if (form.monoFontFamily !== initialForm.monoFontFamily) {
    appearancePatch.monoFontFamily = normalizeFamilyInput(form.monoFontFamily)
  }
  if (form.uiFontSize !== initialForm.uiFontSize) appearancePatch.uiFontSize = Number(form.uiFontSize)
  if (form.terminalFontSize !== initialForm.terminalFontSize) {
    appearancePatch.terminalFontSize = Number(form.terminalFontSize)
  }
  if (Object.keys(appearancePatch).length > 0) patch.appearance = appearancePatch
  const usagePatch: NonNullable<SettingsPatch['usage']> = {}
  if (form.usageClaude !== initialForm.usageClaude) usagePatch.claude = form.usageClaude
  if (form.usageAgy !== initialForm.usageAgy) usagePatch.agy = form.usageAgy
  if (form.usageHidden !== initialForm.usageHidden) usagePatch.hidden = hiddenLimits(form.usageHidden)
  if (Object.keys(usagePatch).length > 0) patch.usage = usagePatch
  return patch
}

export function fontSizeError(value: string, range: { min: number; max: number }): string | undefined {
  return isFontSizeInRange(fontSizeInput(value), range)
    ? undefined
    : `Enter a whole number from ${range.min} to ${range.max}.`
}

// Blank numbers still mean 0, as they always have; only non-numeric text is an error.
export function validateSettingsForm(form: SettingsFormState): SettingsFormErrors {
  const errors: SettingsFormErrors = {}
  for (const key of ['idleMs', 'notifyAfterMs', 'scrollbackRingSize'] as const) {
    if (!Number.isFinite(Number(form[key]))) errors[key] = NUMBER_FIELDS_MESSAGE
  }
  if (!isThemeSlug(form.theme)) errors.theme = 'Choose one of the listed themes.'
  for (const key of ['uiFontFamily', 'monoFontFamily'] as const) {
    const message = validateFontFamily(normalizeFamilyInput(form[key]))
    if (message) errors[key] = message
  }
  const uiFontSizeError = fontSizeError(form.uiFontSize, UI_FONT_SIZE_RANGE)
  if (uiFontSizeError) errors.uiFontSize = uiFontSizeError
  const terminalFontSizeError = fontSizeError(form.terminalFontSize, TERMINAL_FONT_SIZE_RANGE)
  if (terminalFontSizeError) errors.terminalFontSize = terminalFontSizeError
  return errors
}

export function formAppearance(form: SettingsFormState): Appearance | null {
  if (!isThemeSlug(form.theme)) return null
  const uiFontFamily = normalizeFamilyInput(form.uiFontFamily)
  const monoFontFamily = normalizeFamilyInput(form.monoFontFamily)
  if (validateFontFamily(uiFontFamily) || validateFontFamily(monoFontFamily)) return null
  const uiFontSize = fontSizeInput(form.uiFontSize)
  const terminalFontSize = fontSizeInput(form.terminalFontSize)
  if (!isFontSizeInRange(uiFontSize, UI_FONT_SIZE_RANGE)) return null
  if (!isFontSizeInRange(terminalFontSize, TERMINAL_FONT_SIZE_RANGE)) return null
  return { theme: form.theme, uiFontFamily, monoFontFamily, uiFontSize, terminalFontSize }
}

export function appearanceFormDirty(form: SettingsFormState, initialForm: SettingsFormState): boolean {
  return APPEARANCE_FORM_FIELDS.some((key) => form[key] !== initialForm[key])
}

export interface ProjectRootsState {
  roots: string[]
  initialRoots: string[]
  /** Root as written -> its expanded directory, so `~/x` and `/home/me/x` count as the same root. */
  expandedRoots: Record<string, string>
  configPath: string
  warnings: string[]
  loadError: string | null
}

export function sameRoots(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((root, index) => root === b[index])
}

export function toProjectRootsState(result: ConfigShowResult): ProjectRootsState {
  const roots = result.data?.project_roots ?? []
  const effective = result.data?.effective_roots ?? []
  return {
    roots,
    initialRoots: roots,
    expandedRoots: Object.fromEntries(roots.map((root, index) => [root, effective[index] ?? root])),
    configPath: result.data?.config_path ?? '',
    warnings: result.data?.warnings ?? [],
    loadError: result.ok && result.data ? null : (result.message ?? 'cfab config show failed')
  }
}

// Shared by Save and the Locations nav marker, so the two can never disagree about whether roots changed.
export function projectRootsDirty(available: boolean, state: ProjectRootsState | null): boolean {
  return available && state !== null && !sameRoots(state.roots, state.initialRoots)
}

export function settingsFieldId(key: keyof SettingsFormState): string {
  return `cfab-settings-${key}`
}

export function settingsErrorId(key: keyof SettingsFormState): string {
  return `cfab-settings-${key}-error`
}
