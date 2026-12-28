// The Terminal panel: the scrollback ring size and the terminal font size.
import { TERMINAL_FONT_SIZE_RANGE } from '../../../shared/appearance'
import { FieldError } from './FieldError'
import { FontSizeField } from './FontSizeField'
import type { SettingsSectionContext } from './sectionRegistry'
import { settingsErrorId, settingsFieldId } from './settingsForm'

export function TerminalSection({ form, errors, update }: SettingsSectionContext) {
  return (
    <div className="cfab-settings-dialog__section">
      <label className="cfab-settings-dialog__field">
        <span className="cfab-settings-dialog__label">Scrollback ring size (bytes)</span>
        <input
          id={settingsFieldId('scrollbackRingSize')}
          type="number"
          min={0}
          value={form.scrollbackRingSize}
          aria-invalid={errors.scrollbackRingSize ? true : undefined}
          aria-describedby={errors.scrollbackRingSize ? settingsErrorId('scrollbackRingSize') : undefined}
          onChange={(event) => update('scrollbackRingSize', event.target.value)}
        />
        <span className="cfab-settings-dialog__help">Only for shells and agents this app holds itself.</span>
        <FieldError id={settingsErrorId('scrollbackRingSize')} message={errors.scrollbackRingSize} />
      </label>

      <FontSizeField
        id={settingsFieldId('terminalFontSize')}
        label="Terminal font size"
        value={form.terminalFontSize}
        range={TERMINAL_FONT_SIZE_RANGE}
        error={errors.terminalFontSize}
        onChange={(value) => update('terminalFontSize', value)}
      />
    </div>
  )
}

export default TerminalSection
