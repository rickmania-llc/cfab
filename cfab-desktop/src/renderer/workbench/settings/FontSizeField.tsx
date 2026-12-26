// A whole-number font size input with steppers clamped to its range; an invalid value shows inline and blocks Save.
import { Minus, Plus } from 'lucide-react'
import { FieldError } from './FieldError'

export interface FontSizeFieldProps {
  id: string
  label: string
  value: string
  range: { min: number; max: number }
  error?: string
  onChange: (value: string) => void
}

export function FontSizeField({ id, label, value, range, error, onChange }: FontSizeFieldProps) {
  const errorId = `${id}-error`
  const current = value.trim() === '' ? Number.NaN : Number(value)

  function step(delta: number): void {
    const next = Number.isFinite(current) ? Math.round(current) + delta : delta > 0 ? range.min : range.max
    onChange(String(Math.min(range.max, Math.max(range.min, next))))
  }

  return (
    <div className="cfab-settings-dialog__field">
      <label className="cfab-settings-dialog__label" htmlFor={id}>
        {label}
      </label>
      <div className="cfab-settings-dialog__stepper">
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--secondary"
          aria-label={`Decrease ${label.toLowerCase()}`}
          disabled={Number.isFinite(current) && current <= range.min}
          onClick={() => step(-1)}
        >
          <Minus size={12} aria-hidden="true" />
        </button>
        <input
          id={id}
          type="number"
          min={range.min}
          max={range.max}
          step={1}
          value={value}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          onChange={(event) => onChange(event.target.value)}
        />
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--secondary"
          aria-label={`Increase ${label.toLowerCase()}`}
          disabled={Number.isFinite(current) && current >= range.max}
          onClick={() => step(1)}
        >
          <Plus size={12} aria-hidden="true" />
        </button>
        <span className="cfab-settings-dialog__help">
          {range.min}–{range.max} px
        </span>
      </div>
      <FieldError id={errorId} message={error} />
    </div>
  )
}

export default FontSizeField
