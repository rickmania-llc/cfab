// StatusFilter (RD d8-shared-primitives R1). Relocated from
// `components/planning/StatusFilter.tsx` (re-implemented, never imported).
// **Source-verified correction to the FRD**: this is the real two-mode
// `active|archived` segmented toggle -- there is no `all`/`complete` mode.
// Ported verbatim (a pure relocation, behavior-preserving); the D:10
// planning navigator / board header is this primitive's consumer.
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
