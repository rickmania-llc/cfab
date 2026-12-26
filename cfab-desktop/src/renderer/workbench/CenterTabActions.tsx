import { SquareX } from 'lucide-react'
import type { IDockviewHeaderActionsProps } from 'dockview-react'
import { closeAllCenterDocuments, isCenterGroup } from './centerDocument'
import './chrome.css'

// Rendered for every group's tab strip; only center groups get it, since the left navigator dock has no tab set to close.
export function CenterTabActions({ group, containerApi }: IDockviewHeaderActionsProps) {
  if (!isCenterGroup(group)) return null
  return (
    <div className="cfab-tab-strip-actions">
      <button
        type="button"
        title="Close all tabs"
        aria-label="Close all tabs"
        onClick={() => closeAllCenterDocuments(containerApi)}
      >
        <SquareX size={15} />
      </button>
    </div>
  )
}

export default CenterTabActions
