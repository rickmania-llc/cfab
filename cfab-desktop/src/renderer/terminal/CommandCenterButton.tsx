// CommandCenterButton (RD d9-terminal-dock R3; also used by agents/SessionRow's
// "Open in Command Center" row action, R6). The pop-out affordance ->
// `windows.openCommandCenter()` -- wired at D:9, shipped disabled with a
// tooltip until D:15 shipped the W2 window (FRD Resolved Decision 4 /
// Resolved & Carried Decisions §10). D:15 (d15-command-center R7 -- the
// reuse-discipline close-out, once the whole W2 tree is proven to build
// clean) lands the real target this button opens/focuses, so it is
// enabled here.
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
