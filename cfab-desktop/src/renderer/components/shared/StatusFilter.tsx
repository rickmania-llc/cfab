// The Active/Archived toggle of the planning navigator and board.
import { Archive, Circle } from 'lucide-react'
import { cx } from './classNames'

export type StatusFilterMode = 'active' | 'archived'

export interface StatusFilterProps {
  value: StatusFilterMode
  onChange: (filter: StatusFilterMode) => void
}

export function StatusFilter({ value, onChange }: StatusFilterProps) {
  return (
    <div className="cfab-segmented">
      <button
        type="button"
        onClick={() => onChange('active')}
        className={cx('cfab-segmented__btn', value === 'active' && 'cfab-segmented__btn--active')}
        title="Show active epics"
      >
        <Circle size={14} />
        <span>Active</span>
      </button>
      <button
        type="button"
        onClick={() => onChange('archived')}
        className={cx('cfab-segmented__btn', value === 'archived' && 'cfab-segmented__btn--active')}
        title="Show archived epics"
      >
        <Archive size={14} />
        <span>Archived</span>
      </button>
    </div>
  )
}

export default StatusFilter
