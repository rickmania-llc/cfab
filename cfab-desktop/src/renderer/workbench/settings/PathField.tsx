// A directory text field with optional Browse and a Clear that empties it (saved as null).
export interface PathFieldProps {
  id: string
  label: string
  value: string
  placeholder: string
  /** Disables Browse and Clear, e.g. while saving. */
  disabled?: boolean
  onChange: (value: string) => void
  onBrowse?: () => void
}

export function PathField({ id, label, value, placeholder, disabled = false, onChange, onBrowse }: PathFieldProps) {
  return (
    <div className="cfab-settings-dialog__field">
      <label className="cfab-settings-dialog__label" htmlFor={id}>
        {label}
      </label>
      <div className="cfab-settings-dialog__path-row">
        <input id={id} type="text" value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} />
        {onBrowse && (
          <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" disabled={disabled} onClick={onBrowse}>
            Browse…
          </button>
        )}
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--secondary"
          disabled={disabled || value === ''}
          onClick={() => onChange('')}
        >
          Clear
        </button>
      </div>
    </div>
  )
}

export default PathField
