// QuickActionButton (RD d9-terminal-dock R6; MOD of `QuickActionButton.tsx`,
// `cfab-ui/frontend/src/components/terminal/QuickActionButton.tsx`,
// re-implemented, never imported -- Port-Source Facts). Re-targets the
// port's `useOpenTerminal()(prompt, title)` modal-open call onto
// `sessions.spawn` via THIS feature's `useOpenTerminal` (R3/R7's fan-in) --
// one spawn-by-type button per `TERMINAL_SPAWN_OPTION` (New planner /
// knowledge / factory session, Plain shell) -- the SAME set R3's
// TerminalTabStrip split menu offers.
import { useOpenTerminal, type TerminalSpawnOption } from '../hooks/useOpenTerminal'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import './agents.css'

export interface QuickActionButtonProps {
  option: TerminalSpawnOption
}

export function QuickActionButton({ option }: QuickActionButtonProps) {
  const openTerminal = useOpenTerminal()
  const Icon = AGENT_TYPE_ICONS[option.agentType]

  function handleClick(): void {
    void openTerminal(option.agentType === 'shell'
      ? { agentType: 'shell' }
      : { agentType: option.agentType, intent: option.intent! }).catch(
      (err: unknown) => {
        console.error('[agents-navigator] spawn failed:', err)
      }
    )
  }

  return (
    <button type="button" className="cfab-agents-quick-action" onClick={handleClick}>
      <Icon size={14} aria-hidden="true" />
      <span>{option.label}</span>
    </button>
  )
}

export default QuickActionButton
