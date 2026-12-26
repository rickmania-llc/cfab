// A font family input with presets, a reset to the built-in stack, inline validation and a live sample.
import { resolveFontStack, validateFontFamily } from '../../../shared/appearance'
import { FieldError } from './FieldError'
import { normalizeFamilyInput } from './settingsForm'

const BUILT_IN_OPTION = '__builtin__'
const SAMPLE_TEXT = 'The quick brown fox — 0123456789 {}[]'

export interface FontFamilyFieldProps {
  id: string
  label: string
  /** `''` means the built-in stack. */
  value: string
  builtin: string
  presets: readonly string[]
  error?: string
  onChange: (value: string) => void
}

export function FontFamilyField({ id, label, value, builtin, presets, error, onChange }: FontFamilyFieldProps) {
  const errorId = `${id}-error`
  const family = normalizeFamilyInput(value)
  // An invalid entry samples the built-in stack rather than handing the browser a value it would reject.
  const sampleFamily = validateFontFamily(family) === null ? family : null
  return (
    <div className="cfab-settings-dialog__field">
      <label className="cfab-settings-dialog__label" htmlFor={id}>
        {label}
      </label>
      <div className="cfab-settings-dialog__path-row">
        <input
          id={id}
          type="text"
          value={value}
          placeholder="Built-in default"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          onChange={(event) => onChange(event.target.value)}
        />
        <select
          aria-label={`${label} presets`}
          value=""
          onChange={(event) => onChange(event.target.value === BUILT_IN_OPTION ? '' : event.target.value)}
        >
          <option value="" disabled hidden>
            Presets…
          </option>
          <option value={BUILT_IN_OPTION}>Built-in default</option>
          {presets.map((preset) => (
            <option key={preset} value={preset}>
              {preset}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="cfab-dialog__btn cfab-dialog__btn--secondary"
          disabled={value === ''}
          onClick={() => onChange('')}
        >
          Reset to default
        </button>
      </div>
      <FieldError id={errorId} message={error} />
      <p className="cfab-settings-dialog__font-sample" style={{ fontFamily: resolveFontStack(sampleFamily, builtin) }}>
        {SAMPLE_TEXT}
      </p>
    </div>
  )
}

export default FontFamilyField
