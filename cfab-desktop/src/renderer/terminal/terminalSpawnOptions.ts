// The session types every new-session menu offers. A separate leaf module, so the Wall's own window can import them
// without pulling useOpenTerminal's workbench code into its bundle.
import type { InitialIntent, WorkflowName } from '../../shared/ipc'

export interface TerminalSpawnOption {
  agentType: WorkflowName | 'shell'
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
