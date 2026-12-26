// Monaco themes and fonts driven by the window's appearance. Monaco's theme is page-global, so one subscription
// re-themes every editor and only font options are pushed to each registered editor.
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js'
import { BUILTIN_MONO_FONT_STACK, resolveFontStack, type Appearance } from '../../shared/appearance'
import { toMonacoHex } from '../../shared/color'
import { THEME_LIST, type Theme, type ThemeSlug } from '../../shared/themes'
import { getEffectiveAppearance, subscribeAppearance } from '../components/shared/appearanceRuntime'

export interface MonacoFontOptions {
  fontFamily: string
  fontSize: number
}

interface FontOptionsTarget {
  updateOptions(options: MonacoFontOptions): void
}

const editors = new Set<FontOptionsTarget>()
let synced = false

export function monacoThemeName(slug: ThemeSlug): string {
  return `cfab-${slug}`
}

// Token rules take a bare six-digit hex.
function tokenColor(value: string): string {
  return toMonacoHex(value).slice(1, 7)
}

export function buildMonacoThemeData(theme: Theme): monaco.editor.IStandaloneThemeData {
  const colors = theme.colors
  return {
    base: theme.type === 'light' ? 'vs' : 'vs-dark',
    inherit: true,
    rules: [
      { token: 'keyword', foreground: tokenColor(colors['hljs-keyword']) },
      { token: 'string', foreground: tokenColor(colors['hljs-string']) }
    ],
    colors: {
      'editor.background': toMonacoHex(colors.card),
      'editor.foreground': toMonacoHex(colors['card-foreground']),
      'editorLineNumber.foreground': toMonacoHex(colors['muted-foreground']),
      'editorCursor.foreground': toMonacoHex(colors.primary),
      'editor.selectionBackground': toMonacoHex(colors.primary, 0.3),
      'editorWidget.background': toMonacoHex(colors.card),
      'editorGutter.background': toMonacoHex(colors.card),
      'minimap.background': toMonacoHex(colors.card),
      'editor.lineHighlightBackground': toMonacoHex(colors.muted),
      'diffEditor.insertedTextBackground': toMonacoHex(colors['status-success'], 0.22),
      'diffEditor.removedTextBackground': toMonacoHex(colors['status-error'], 0.22),
      'diffEditor.insertedLineBackground': toMonacoHex(colors['status-success'], 0.1),
      'diffEditor.removedLineBackground': toMonacoHex(colors['status-error'], 0.1),
      'diffEditorGutter.insertedLineBackground': toMonacoHex(colors['status-success'], 0.18),
      'diffEditorGutter.removedLineBackground': toMonacoHex(colors['status-error'], 0.18)
    }
  }
}

// Code panels are UI content, so they follow the UI size (14 at the default 16) rather than the terminal size.
export function monacoFontOptions(appearance: Appearance): MonacoFontOptions {
  return {
    fontFamily: resolveFontStack(appearance.monoFontFamily, BUILTIN_MONO_FONT_STACK),
    fontSize: Math.round((appearance.uiFontSize * 14) / 16)
  }
}

export function syncMonacoAppearance(): void {
  if (synced) return
  synced = true
  for (const theme of THEME_LIST) monaco.editor.defineTheme(monacoThemeName(theme.slug), buildMonacoThemeData(theme))
  monaco.editor.setTheme(monacoThemeName(getEffectiveAppearance().theme))
  subscribeAppearance((appearance) => {
    monaco.editor.setTheme(monacoThemeName(appearance.theme))
    const fontOptions = monacoFontOptions(appearance)
    for (const editor of editors) editor.updateOptions(fontOptions)
    // Cached glyph widths from the old font would misplace the cursor and selection.
    monaco.editor.remeasureFonts()
  })
}

export function registerMonacoEditor(editor: FontOptionsTarget): () => void {
  editors.add(editor)
  return () => {
    editors.delete(editor)
  }
}
