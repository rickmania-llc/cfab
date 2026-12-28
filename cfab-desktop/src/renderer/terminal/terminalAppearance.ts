// The appearance-driven xterm options shared by interactive terminal views and the tiles of the Wall.
import type { ITheme } from '@xterm/xterm'
import { BUILTIN_MONO_FONT_STACK, resolveFontStack, type Appearance } from '../../shared/appearance'
import { THEMES } from '../../shared/themes'
import { buildTerminalTheme } from './buildTerminalTheme'

export interface TerminalAppearanceOptions {
  theme: ITheme
  fontFamily: string
  fontSize: number
}

export function terminalOptionsFor(appearance: Appearance): TerminalAppearanceOptions {
  return {
    theme: buildTerminalTheme(THEMES[appearance.theme].colors),
    fontFamily: resolveFontStack(appearance.monoFontFamily, BUILTIN_MONO_FONT_STACK),
    fontSize: appearance.terminalFontSize
  }
}
