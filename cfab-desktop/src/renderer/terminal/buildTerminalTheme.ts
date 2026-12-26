// Takes resolved theme colors rather than reading CSS variables, so a terminal never sees the previous theme's
// values in the window between the theme changing and the stylesheet catching up.
import type { ITheme } from '@xterm/xterm'
import { isLightBackground } from '../../shared/color'
import { DARK_ANSI, LIGHT_ANSI, type ThemeColorKey } from '../../shared/themes'

// ANSI follows the terminal background, not the theme type: GitHub Light keeps a dark terminal and the dark set.
export function buildTerminalTheme(colors: Record<ThemeColorKey, string>): ITheme {
  const background = colors['terminal-bg']
  const foreground = colors['terminal-fg']
  return {
    background,
    foreground,
    cursor: colors['terminal-cursor'],
    cursorAccent: background,
    selectionBackground: colors['chrome-border'],
    selectionForeground: foreground,
    ...(isLightBackground(background) ? LIGHT_ANSI : DARK_ANSI)
  }
}

export default buildTerminalTheme
