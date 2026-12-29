// The Settings dialog's nav, panel switch and markers all derive from SETTINGS_SECTIONS. A new section needs a
// component, its fields in settingsForm.ts and an entry here. This stays .ts for the react-refresh lint rule, so
// render uses createElement. State outside the form (as Project roots has) also needs a context slice and isDirty.
import { createElement, type ReactNode } from 'react'
import { Bell, Bot, FolderOpen, Gauge, Info, Layers, Palette, SquareTerminal, type LucideIcon } from 'lucide-react'
import type { AgentCapabilityResponse, AgentClient } from '../../../shared/ipc'
import type { SystemInfo } from '../../../shared/types/system'
import { AboutSection } from './AboutSection'
import { AgentsSection } from './AgentsSection'
import { AppearanceSection } from './AppearanceSection'
import { LocationsSection } from './LocationsSection'
import { NotificationsSection } from './NotificationsSection'
import { SessionsSection } from './SessionsSection'
import { TerminalSection } from './TerminalSection'
import { UsageSection } from './UsageSection'
import {
  projectRootsDirty,
  type ProjectRootsState,
  type SettingsFormErrors,
  type SettingsFormState
} from './settingsForm'

export interface ProjectRootsSlice {
  /** False when the CLI lacks `config show` or `config project-roots set`; the editor is hidden. */
  available: boolean
  /** Null until this open's `cfab config show` resolves. */
  state: ProjectRootsState | null
  setRoots: (roots: string[]) => void
}

export interface AgentCapabilityState {
  capabilities: Partial<Record<AgentClient, AgentCapabilityResponse>>
  errors: Partial<Record<AgentClient, string>>
  refresh: (client: AgentClient) => void
}

export interface SettingsSectionContext {
  form: SettingsFormState
  initialForm: SettingsFormState
  errors: SettingsFormErrors
  update: <K extends keyof SettingsFormState>(key: K, value: SettingsFormState[K]) => void
  goToSection: (id: string, focusField?: keyof SettingsFormState) => void
  agentCapabilities: AgentCapabilityState
  projectRoots: ProjectRootsSlice
  isSaving: boolean
  /** From the main process, not the form; null until the first answer arrives. */
  system: SystemInfo | null
}

export interface SettingsSectionDef {
  id: string
  label: string
  icon?: LucideIcon
  /** Form fields this section owns -- drives the nav dirty/error markers. */
  fields: readonly (keyof SettingsFormState)[]
  /** Extra dirty source for state that lives outside the form. */
  isDirty?: (ctx: SettingsSectionContext) => boolean
  /** Something in the section needs a person's attention; the nav shows a marker. */
  needsAttention?: (ctx: SettingsSectionContext) => boolean
  render: (ctx: SettingsSectionContext) => ReactNode
}

const locations: SettingsSectionDef = {
  id: 'locations',
  label: 'Locations',
  icon: FolderOpen,
  fields: ['cfabDirOverride', 'defaultCwd'],
  isDirty: (ctx) => projectRootsDirty(ctx.projectRoots.available, ctx.projectRoots.state),
  render: (ctx) => createElement(LocationsSection, ctx)
}

const agents: SettingsSectionDef = {
  id: 'agents',
  label: 'Agents',
  icon: Bot,
  fields: ['enabledClients', 'preferredClient', 'claudeModel', 'claudeEffort', 'codexModel', 'codexEffort', 'agyModel', 'agyEffort', 'claudeArgs'],
  render: (ctx) => createElement(AgentsSection, ctx)
}

// Acts at once, so it owns no form field.
const sessions: SettingsSectionDef = {
  id: 'sessions',
  label: 'Sessions',
  icon: Layers,
  fields: [],
  render: (ctx) => createElement(SessionsSection, ctx)
}

const terminal: SettingsSectionDef = {
  id: 'terminal',
  label: 'Terminal',
  icon: SquareTerminal,
  fields: ['scrollbackRingSize', 'terminalFontSize'],
  render: (ctx) => createElement(TerminalSection, ctx)
}

const notifications: SettingsSectionDef = {
  id: 'notifications',
  label: 'Notifications',
  icon: Bell,
  fields: ['notificationPolicyMode', 'idleMs', 'notifyAfterMs'],
  render: (ctx) => createElement(NotificationsSection, ctx)
}

const usage: SettingsSectionDef = {
  id: 'usage',
  label: 'Usage',
  icon: Gauge,
  fields: ['usageClaude', 'usageAgy', 'usageHidden'],
  render: (ctx) => createElement(UsageSection, ctx)
}

const appearance: SettingsSectionDef = {
  id: 'appearance',
  label: 'Appearance',
  icon: Palette,
  fields: ['theme', 'uiFontFamily', 'monoFontFamily', 'uiFontSize'],
  render: (ctx) => createElement(AppearanceSection, ctx)
}

// Owns no form field, so it is never dirty.
const about: SettingsSectionDef = {
  id: 'about',
  label: 'About',
  icon: Info,
  fields: [],
  needsAttention: (ctx) => (ctx.system?.attention.length ?? 0) > 0,
  render: (ctx) => createElement(AboutSection, ctx)
}

export const SETTINGS_SECTIONS: readonly SettingsSectionDef[] = [locations, agents, sessions, terminal, notifications, usage, appearance, about]

export function isSectionDirty(section: SettingsSectionDef, ctx: SettingsSectionContext): boolean {
  return section.fields.some((key) => ctx.form[key] !== ctx.initialForm[key]) || (section.isDirty?.(ctx) ?? false)
}

export function sectionHasErrors(section: SettingsSectionDef, errors: SettingsFormErrors): boolean {
  return section.fields.some((key) => errors[key] !== undefined)
}
