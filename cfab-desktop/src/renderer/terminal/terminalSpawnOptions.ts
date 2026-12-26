// terminalSpawnOptions (RD d9-terminal-dock R3/R6; extracted per QC W-3 / RD
// d15-command-center R7). The New-planner/knowledge/factory/review/Plain-shell
// spawn-by-type set, factored OUT of `hooks/useOpenTerminal.ts` into this
// leaf module so a pure CONSUMER of the constant (e.g. the Command Center's
// CCHeader, loaded in W2) does not transitively drag `useOpenTerminal`'s
// workbench coupling -- `useWorkbenchStore.getState().dockviewApi` via
// `revealTerminalDock` -- into its renderer bundle. This module's ONLY
// dependency is the `SessionAgentType` TYPE (erased at build), so importing
// it pulls nothing runtime into the W2 chunk: 0 workbench/dockview tokens
// (R7 reuse discipline -- "W2 is not maximally workbench-free" smudge
// closed). `useOpenTerminal.ts` re-exports both names, so every existing W1
// importer keeps working through the same `../hooks/useOpenTerminal` path.
import type { InitialIntent, SessionAgentType } from '../../shared/ipc'

/** The New-planner/knowledge/factory/review/Plain-shell spawn-by-type set (RD R3/R6) -- shared verbatim between TerminalTabStrip's `+` split menu (R3) and the agents-navigator's QuickActionButton group (R6), per the RD's own "the same set" callout. Planner/knowledge/factory/review stage their slash command (visible-not-executed, R4); Plain shell stages nothing. */
export interface TerminalSpawnOption {
  agentType: SessionAgentType
  label: string
  intent?: InitialIntent
}

export const TERMINAL_SPAWN_OPTIONS: readonly TerminalSpawnOption[] = [
  { agentType: 'planner', label: 'New planner session', intent: { kind: 'workflow', workflow: 'planner', taskSuffix: '' } },
  { agentType: 'knowledge', label: 'New knowledge session', intent: { kind: 'workflow', workflow: 'knowledge', taskSuffix: '' } },
  { agentType: 'factory', label: 'New factory session', intent: { kind: 'workflow', workflow: 'factory', taskSuffix: '' } },
  { agentType: 'review', label: 'New review session', intent: { kind: 'workflow', workflow: 'review', taskSuffix: '' } },
  { agentType: 'shell', label: 'Plain shell' }
]
