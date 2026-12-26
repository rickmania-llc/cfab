// The Appearance panel: the theme picker, UI and monospace fonts, the UI font size, and a jump to the terminal font
// size.
import { BUILTIN_MONO_FONT_STACK, BUILTIN_UI_FONT_STACK, UI_FONT_SIZE_RANGE } from '../../../shared/appearance'
import { FontFamilyField } from './FontFamilyField'
import { FontSizeField } from './FontSizeField'
import { ThemePicker } from './ThemePicker'
import type { SettingsSectionContext } from './sectionRegistry'
import { settingsFieldId } from './settingsForm'

const UI_FONT_PRESETS = ['Inter', 'Segoe UI', 'Roboto', 'Ubuntu', 'system-ui'] as const
const MONO_FONT_PRESETS = ['JetBrains Mono', 'Fira Code', 'Cascadia Code', 'Source Code Pro', 'DejaVu Sans Mono'] as const

export function AppearanceSection({ form, errors, update, goToSection }: SettingsSectionContext) {
  return (
    <div className="cfab-settings-dialog__section">
      <div className="cfab-settings-dialog__field">
        <span className="cfab-settings-dialog__label">Theme</span>
        <ThemePicker value={form.theme} onChange={(slug) => update('theme', slug)} />
      </div>
      <FontFamilyField
        id={settingsFieldId('uiFontFamily')}
        label="UI font"
        value={form.uiFontFamily}
        builtin={BUILTIN_UI_FONT_STACK}
        presets={UI_FONT_PRESETS}
        error={errors.uiFontFamily}
        onChange={(value) => update('uiFontFamily', value)}
      />
      <FontFamilyField
        id={settingsFieldId('monoFontFamily')}
        label="Monospace font"
        value={form.monoFontFamily}
        builtin={BUILTIN_MONO_FONT_STACK}
        presets={MONO_FONT_PRESETS}
        error={errors.monoFontFamily}
        onChange={(value) => update('monoFontFamily', value)}
      />
      <FontSizeField
        id={settingsFieldId('uiFontSize')}
        label="UI font size"
        value={form.uiFontSize}
        range={UI_FONT_SIZE_RANGE}
        error={errors.uiFontSize}
        onChange={(value) => update('uiFontSize', value)}
      />
      <button
        type="button"
        className="cfab-settings-dialog__link"
        onClick={() => goToSection('terminal', 'terminalFontSize')}
      >
        Terminal font size → Terminal
      </button>
    </div>
  )
}

export default AppearanceSection
