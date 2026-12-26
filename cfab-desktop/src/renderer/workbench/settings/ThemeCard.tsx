// One theme's preview card. Preview colors come from that theme's own data, so every card shows its palette whatever
// theme is active; only the card chrome follows the active theme's tokens.
import type { Ref } from 'react'
import { Check } from 'lucide-react'
import type { Theme } from '../../../shared/themes'
import { cx } from '../../components/shared/classNames'
import { buildTerminalTheme } from '../../terminal/buildTerminalTheme'

export interface ThemeCardProps {
  theme: Theme
  selected: boolean
  tabIndex: number
  ref?: Ref<HTMLButtonElement>
  onSelect: () => void
  onFocus: () => void
}

export function ThemeCard({ theme, selected, tabIndex, ref, onSelect, onFocus }: ThemeCardProps) {
  const { colors } = theme
  const terminal = buildTerminalTheme(colors)
  const swatches = [colors.background, colors.card, colors.primary, colors.accent, colors.foreground]
  return (
    <button
      ref={ref}
      type="button"
      role="radio"
      aria-checked={selected}
      tabIndex={tabIndex}
      className={cx('cfab-theme-card', selected && 'cfab-theme-card--selected')}
      onClick={onSelect}
      onFocus={onFocus}
    >
      <span className="cfab-theme-card__header">
        <span className="cfab-theme-card__name">{theme.name}</span>
        <span className="cfab-theme-card__type">{theme.type === 'light' ? 'Light' : 'Dark'}</span>
        {selected && (
          <span className="cfab-theme-card__check" aria-hidden="true">
            <Check size={10} strokeWidth={3} />
          </span>
        )}
      </span>
      <span className="cfab-theme-card__swatches" aria-hidden="true">
        {swatches.map((color, index) => (
          <span key={index} className="cfab-theme-card__swatch" style={{ backgroundColor: color }} />
        ))}
      </span>
      <span
        className="cfab-theme-card__preview"
        aria-hidden="true"
        style={{ backgroundColor: colors.background, borderColor: colors.border }}
      >
        <span
          className="cfab-theme-card__titlebar"
          style={{ backgroundColor: colors.card, borderBottomColor: colors.border }}
        >
          <span className="cfab-theme-card__dot" style={{ backgroundColor: colors.primary }} />
        </span>
        <span className="cfab-theme-card__text">
          <span className="cfab-theme-card__line" style={{ backgroundColor: colors.foreground }} />
          <span className="cfab-theme-card__line cfab-theme-card__line--short" style={{ backgroundColor: colors['muted-foreground'] }} />
        </span>
        <span className="cfab-theme-card__terminal" style={{ backgroundColor: colors['terminal-bg'] }}>
          <span style={{ color: terminal.green }}>➜</span> <span style={{ color: terminal.blue }}>~/project</span>{' '}
          <span style={{ color: terminal.yellow }}>main</span>
        </span>
      </span>
    </button>
  )
}

export default ThemeCard
