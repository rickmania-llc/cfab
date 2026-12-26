// FileChangedIndicator (RD d13-code-panels R2, component-catalog §8.2) -- a
// subtle "changed on disk — reloaded" pulse in the `ViewerHeader`. Renders
// nothing until the first live reload, then shows briefly and clears itself.
import { useEffect, useState } from 'react'

export interface FileChangedIndicatorProps {
  /** Bump this (`useCodeFile`'s `reloadToken`) to trigger one pulse; `0`/unchanged renders nothing. */
  pulseKey: number
}

const PULSE_DURATION_MS = 1400

export function FileChangedIndicator({ pulseKey }: FileChangedIndicatorProps) {
  const [visible, setVisible] = useState(false)

  // Synchronizes an external signal (a new `pulseKey`) into a transient
  // visibility flag, then clears it after a timeout -- the effect body IS
  // the synchronization (mirrors `KnowledgeGraph.tsx`'s own entrance-
  // highlight timer, the same class of "clear a transient flag on a timer"
  // effect elsewhere in this codebase).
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
