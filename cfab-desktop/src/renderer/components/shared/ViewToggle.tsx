// ViewToggle (RD d8-shared-primitives R1). Ports the `cards|graph`
// segmented base from `components/knowledge/ViewToggle.tsx` (re-
// implemented, never imported), then MODs it per catalog 3.9: the source
// renders NO counts and is fixed to `cards|graph` (source-verified
// correction to the FRD/catalog) -- this generalizes the two options into a
// caller-supplied `options` list (each with an optional `count`) so the
// same primitive also serves the `active|executed` axis
// (`Active (4) | Executed (7)`), while keeping the `{value, onChange}`
// shape and the exact `cards|graph`-with-no-counts default behavior when a
// consumer passes no `options` at all.
import { GitFork, LayoutGrid, type LucideIcon } from 'lucide-react'
import { cx } from './classNames'

export type ViewMode = 'cards' | 'graph' | 'active' | 'executed'

export interface ViewToggleOption {
  value: string
  label: string
  icon?: LucideIcon
  /** Catalog 3.9's optional per-option count -- omitted entirely (not `"(0)"`) when `undefined`, matching the ported `cards|graph` axis's no-count look. */
  count?: number
}

const DEFAULT_OPTIONS: readonly ViewToggleOption[] = [
  { value: 'cards', label: 'Cards', icon: LayoutGrid },
  { value: 'graph', label: 'Graph', icon: GitFork }
]

export interface ViewToggleProps {
  value: string
  onChange: (value: string) => void
  /** Defaults to the ported `cards|graph` pair. Pass the `active|executed` pair (with `count`s) or any other two-option axis a consumer needs. */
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
