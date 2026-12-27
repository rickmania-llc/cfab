import { MonitorPlay } from 'lucide-react'

export interface CommandCenterButtonProps {
  className?: string
}

const TOOLTIP = 'Open Command Center'

export function CommandCenterButton({ className }: CommandCenterButtonProps) {
  function handleClick(): void {
    void window.cfab.windows.openCommandCenter()
  }

  return (
    <button
      type="button"
      className={className ? `cfab-terminal-cc-button ${className}` : 'cfab-terminal-cc-button'}
      title={TOOLTIP}
      aria-label={TOOLTIP}
      onClick={handleClick}
    >
      <MonitorPlay size={14} />
    </button>
  )
}

export default CommandCenterButton
