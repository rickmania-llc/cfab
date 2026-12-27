// A segmented toggle, by default between the card and graph views.
import { GitFork, LayoutGrid, type LucideIcon } from 'lucide-react'
import { cx } from './classNames'

export type ViewMode = 'cards' | 'graph' | 'active' | 'executed'

export interface ViewToggleOption {
  value: string
  label: string
  icon?: LucideIcon
  /** Shown as `(n)` after the label when given. */
  count?: number
}

const DEFAULT_OPTIONS: readonly ViewToggleOption[] = [
  { value: 'cards', label: 'Cards', icon: LayoutGrid },
  { value: 'graph', label: 'Graph', icon: GitFork }
]

export interface ViewToggleProps {
  value: string
  onChange: (value: string) => void
  /** Defaults to Cards and Graph. */
  options?: readonly ViewToggleOption[]
}

export function ViewToggle({ value, onChange, options = DEFAULT_OPTIONS }: ViewToggleProps) {
  return (
    <div className="cfab-segmented">
      {options.map((option) => {
        const Icon = option.icon
        const isActive = value === option.value
        return (
          <button
            key={option.value}
            type="button"
            onClick={() => onChange(option.value)}
            className={cx('cfab-segmented__btn', isActive && 'cfab-segmented__btn--active')}
            title={option.label}
          >
            {Icon && <Icon size={14} />}
            <span>
              {option.label}
              {option.count !== undefined ? ` (${option.count})` : ''}
            </span>
          </button>
        )
      })}
    </div>
  )
}

export default ViewToggle
