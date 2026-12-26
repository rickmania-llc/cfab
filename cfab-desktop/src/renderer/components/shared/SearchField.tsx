// SearchField (RD d8-shared-primitives R9, catalog 3.10; NEW -- no direct
// port). An inline, controlled filter input sat at the top of a navigator --
// LOCAL tree filtering of that navigator's already-loaded items. This
// feature ships the input primitive only; the filtering logic + the tree it
// filters over are each consuming navigator's own (D:9/D:10/D:12).
//
// Deliberately distinct from the D:14 global command palette (catalog
// 3.10): no cross-entity search, no FTS, no actions/sessions/perspectives
// results -- and this component never registers or intercepts the
// `Ctrl+Shift+P` palette keybinding.
import type { ChangeEvent, KeyboardEvent } from 'react'
import { Search, X } from 'lucide-react'
import { cx } from './classNames'

export interface SearchFieldProps {
  value: string
  onChange: (value: string) => void
  placeholder?: string
  className?: string
  ariaLabel?: string
}

export function SearchField({ value, onChange, placeholder = 'Filter…', className, ariaLabel }: SearchFieldProps) {
  function handleChange(event: ChangeEvent<HTMLInputElement>): void {
    onChange(event.target.value)
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>): void {
    if (event.key === 'Escape') {
      // Esc clears the filter (R9) -- stop the keystroke here so a host
      // navigator's own Esc handling (e.g. closing a panel) doesn't also
      // fire on the same keystroke.
      event.stopPropagation()
      onChange('')
    }
    // No `Ctrl+Shift+P` (or any modifier-combo) check anywhere in this
    // component, deliberately -- that shortcut belongs to the D:14 global
    // palette alone; this local filter must never capture it.
  }

  return (
    <div className={cx('cfab-search', className)}>
      <Search size={14} className="cfab-search__icon" aria-hidden="true" />
      <input
        type="text"
        value={value}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        placeholder={placeholder}
        aria-label={ariaLabel ?? placeholder}
        className="cfab-search__input"
      />
      {value.length > 0 && (
        <button
          type="button"
          className="cfab-search__clear"
          aria-label="Clear filter"
          onClick={() => onChange('')}
        >
          <X size={12} />
        </button>
      )}
    </div>
  )
}

export default SearchField
