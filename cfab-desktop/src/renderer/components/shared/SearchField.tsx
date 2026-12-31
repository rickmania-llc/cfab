// A navigator's filter over its own loaded items; search across entities is the command palette's job.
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
    // An empty field has nothing to clear, so there the key is left to the host, such as a dialog that closes with it.
    if (event.key === 'Escape' && value !== '') {
      event.stopPropagation()
      onChange('')
    }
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
