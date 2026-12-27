// A short "changed on disk" note in the viewer's header after each live reload.
import { useEffect, useState } from 'react'

export interface FileChangedIndicatorProps {
  /** Each new value above 0 shows the note once. */
  pulseKey: number
}

const PULSE_DURATION_MS = 1400

export function FileChangedIndicator({ pulseKey }: FileChangedIndicatorProps) {
  const [visible, setVisible] = useState(false)

  useEffect(() => {
    if (pulseKey <= 0) return undefined
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setVisible(true)
    const timer = window.setTimeout(() => setVisible(false), PULSE_DURATION_MS)
    return () => window.clearTimeout(timer)
  }, [pulseKey])

  if (!visible) return null

  return (
    <span className="cfab-file-changed-indicator" role="status" aria-live="polite">
      changed on disk — reloaded
    </span>
  )
}

export default FileChangedIndicator
