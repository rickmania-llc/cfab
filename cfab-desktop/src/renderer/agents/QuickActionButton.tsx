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
