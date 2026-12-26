// The persisted appearance settings group. DOM-free: main, preload and every renderer window import it.
import { isThemeSlug, THEMES, type ThemeColorKey, type ThemeSlug, type ThemeType } from './themes'

export interface Appearance {
  theme: ThemeSlug
  /** `null` uses `BUILTIN_UI_FONT_STACK`. */
  uiFontFamily: string | null
  /** `null` uses `BUILTIN_MONO_FONT_STACK`. */
  monoFontFamily: string | null
  uiFontSize: number
  terminalFontSize: number
}

export type AppearancePatch = Partial<Appearance>

/** An appearance together with the settings revision it was read at. */
export interface AppearanceSnapshot {
  revision: number
  appearance: Appearance
}

export const UI_FONT_SIZE_RANGE = { min: 11, max: 18 } as const
export const TERMINAL_FONT_SIZE_RANGE = { min: 8, max: 32 } as const

export const BUILTIN_UI_FONT_STACK = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
export const BUILTIN_MONO_FONT_STACK = "'JetBrains Mono', 'Fira Code', Menlo, Monaco, 'Courier New', monospace"

// 16 is the browser default body size, which is what the UI rendered at before this setting existed.
export const DEFAULT_APPEARANCE: Appearance = {
  theme: 'obsidian',
  uiFontFamily: null,
  monoFontFamily: null,
  uiFontSize: 16,
  terminalFontSize: 14
}

// Copies only known keys, so unknown keys in an IPC patch never reach the stored settings.
export function mergeAppearance(current: Appearance, patch: AppearancePatch | undefined): Appearance {
  if (!patch) return { ...current }
  return {
    theme: patch.theme !== undefined ? patch.theme : current.theme,
    uiFontFamily: patch.uiFontFamily !== undefined ? patch.uiFontFamily : current.uiFontFamily,
    monoFontFamily: patch.monoFontFamily !== undefined ? patch.monoFontFamily : current.monoFontFamily,
    uiFontSize: patch.uiFontSize !== undefined ? patch.uiFontSize : current.uiFontSize,
    terminalFontSize: patch.terminalFontSize !== undefined ? patch.terminalFontSize : current.terminalFontSize
  }
}

const MAX_FONT_FAMILY_LENGTH = 200

interface SizeRange {
  min: number
  max: number
}

// Families reach stylesheets unescaped, so anything that could break out of the font-family value is refused.
export function validateFontFamily(value: unknown): string | null {
  if (value === null) return null
  if (typeof value !== 'string') return 'Font family must be text.'
  if (value.trim() === '') return 'Font family must not be empty.'
  if (value !== value.trim()) return 'Font family must not start or end with spaces.'
  if (value.length > MAX_FONT_FAMILY_LENGTH) return `Font family must be at most ${MAX_FONT_FAMILY_LENGTH} characters.`
  if (/[;{}<>\\]/.test(value)) return 'Font family must not contain ; { } < > or \\.'
  if (/\p{Cc}/u.test(value)) return 'Font family must not contain line breaks, tabs or other control characters.'
  return isFontList(value) ? fontListError(value) : null
}

function isFontList(family: string): boolean {
  return /[,'"]/.test(family)
}

// Unquoted names must be CSS identifiers; escapes are impossible here because `\` is already refused.
const CSS_IDENTIFIER = /^(?:--|-?[A-Za-z_\u0080-\u{10FFFF}])[\w\u0080-\u{10FFFF}-]*$/u
const RESERVED_FAMILY_KEYWORDS = new Set(['inherit', 'initial', 'unset', 'revert', 'revert-layer', 'default'])

// A list is used verbatim, so one malformed entry would invalidate the whole stack, built-in fallback included.
function fontListError(value: string): string | null {
  const entries: string[] = []
  let entry = ''
  let quote: string | null = null
  for (const char of value) {
    if (quote === null && char === ',') {
      entries.push(entry)
      entry = ''
      continue
    }
    if (quote === null && (char === '"' || char === "'")) quote = char
    else if (char === quote) quote = null
    entry += char
  }
  if (quote !== null) return 'Font family has a quote that is never closed.'
  entries.push(entry)
  for (const raw of entries) {
    const name = raw.replace(/^ +| +$/g, '')
    if (name === '' || name === '""' || name === "''") return 'Font family list must not have an empty entry.'
    if (/^"[^"]*"$|^'[^']*'$/.test(name)) continue
    const words = name.split(/ +/)
    if (!words.every((word) => CSS_IDENTIFIER.test(word))) {
      return 'In a font list, put names that start with a digit or contain symbols in quotes, e.g. "3270 Nerd Font".'
    }
    if (words.length === 1 && RESERVED_FAMILY_KEYWORDS.has(name.toLowerCase())) {
      return `In a font list, put ${name} in quotes to use it as a font name.`
    }
    if (words.length > 1 && isGenericFamilyKeyword(words[0])) {
      return `In a font list, put ${name} in quotes; a name starting with ${words[0]} is read as a generic family.`
    }
  }
  return null
}

// Chromium takes a leading generic keyword as a whole entry, so an unquoted `Serif Gothic` invalidates the list.
function isGenericFamilyKeyword(word: string): boolean {
  const lower = word.toLowerCase()
  return GENERIC_FONT_FAMILIES.has(lower) || lower.startsWith('-webkit-')
}

export function isFontSizeInRange(value: unknown, range: SizeRange): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= range.min && value <= range.max
}

export function validateAppearance(appearance: Appearance): void {
  if (!isThemeSlug(appearance.theme)) throw new Error('settings.appearance.theme must be a known theme')
  for (const [key, range] of [
    ['uiFontSize', UI_FONT_SIZE_RANGE],
    ['terminalFontSize', TERMINAL_FONT_SIZE_RANGE]
  ] as const) {
    if (!isFontSizeInRange(appearance[key], range)) {
      throw new Error(`settings.appearance.${key} must be an integer from ${range.min} to ${range.max}`)
    }
  }
  for (const key of ['uiFontFamily', 'monoFontFamily'] as const) {
    const error = validateFontFamily(appearance[key])
    if (error) throw new Error(`settings.appearance.${key} is invalid: ${error}`)
  }
}

// Each field falls back on its own, so one bad value never discards the rest of a stored group.
export function normalizeAppearance(raw: unknown): Appearance {
  if (!raw || typeof raw !== 'object') return { ...DEFAULT_APPEARANCE }
  const value = raw as Record<string, unknown>
  return {
    theme: isThemeSlug(value.theme) ? value.theme : DEFAULT_APPEARANCE.theme,
    uiFontFamily: normalizeFontFamily(value.uiFontFamily, DEFAULT_APPEARANCE.uiFontFamily),
    monoFontFamily: normalizeFontFamily(value.monoFontFamily, DEFAULT_APPEARANCE.monoFontFamily),
    uiFontSize: isFontSizeInRange(value.uiFontSize, UI_FONT_SIZE_RANGE)
      ? value.uiFontSize
      : DEFAULT_APPEARANCE.uiFontSize,
    terminalFontSize: isFontSizeInRange(value.terminalFontSize, TERMINAL_FONT_SIZE_RANGE)
      ? value.terminalFontSize
      : DEFAULT_APPEARANCE.terminalFontSize
  }
}

function normalizeFontFamily(value: unknown, fallback: string | null): string | null {
  return value === undefined || validateFontFamily(value) !== null ? fallback : (value as string | null)
}

export function sameAppearance(a: Appearance, b: Appearance): boolean {
  return (
    a.theme === b.theme &&
    a.uiFontFamily === b.uiFontFamily &&
    a.monoFontFamily === b.monoFontFamily &&
    a.uiFontSize === b.uiFontSize &&
    a.terminalFontSize === b.terminalFontSize
  )
}

// Generic keywords only work unquoted; quoted, "system-ui" would be looked up as a font literally named that.
const GENERIC_FONT_FAMILIES = new Set([
  'serif',
  'sans-serif',
  'monospace',
  'cursive',
  'fantasy',
  'system-ui',
  'ui-serif',
  'ui-sans-serif',
  'ui-monospace',
  'ui-rounded',
  'math',
  'emoji',
  'fangsong'
])

// The built-in stack always follows, so an uninstalled family falls back instead of rendering in the UA default.
export function resolveFontStack(family: string | null, builtin: string): string {
  if (family === null) return builtin
  if (isFontList(family) || GENERIC_FONT_FAMILIES.has(family)) return `${family}, ${builtin}`
  return `"${family}", ${builtin}`
}

export function resolveAppearanceTokens(appearance: Appearance): Record<string, string> {
  const colors = THEMES[appearance.theme].colors
  const tokens: Record<string, string> = {}
  for (const key of Object.keys(colors) as ThemeColorKey[]) tokens[`--cfab-${key}`] = colors[key]
  tokens['--cfab-font-ui'] = resolveFontStack(appearance.uiFontFamily, BUILTIN_UI_FONT_STACK)
  tokens['--cfab-font-mono'] = resolveFontStack(appearance.monoFontFamily, BUILTIN_MONO_FONT_STACK)
  tokens['--cfab-font-size-ui'] = `${appearance.uiFontSize}px`
  tokens['--cfab-font-size-terminal'] = `${appearance.terminalFontSize}px`
  return tokens
}

export function colorSchemeFor(appearance: Appearance): ThemeType {
  return THEMES[appearance.theme].type
}

// The doubled :root outranks tokens.css's :root fallback whatever order the stylesheets load in.
export function appearanceToCssText(appearance: Appearance): string {
  const declarations = Object.entries(resolveAppearanceTokens(appearance)).map(([name, value]) => `${name}: ${value};`)
  return `:root:root { ${declarations.join(' ')} color-scheme: ${colorSchemeFor(appearance)}; }`
}

export const APPEARANCE_ARG_PREFIX = '--cfab-appearance='

// Base64 of UTF-8 JSON, so any font name survives the trip through argv.
export function encodeAppearanceArg(snapshot: AppearanceSnapshot): string {
  let binary = ''
  for (const byte of new TextEncoder().encode(JSON.stringify(snapshot))) binary += String.fromCharCode(byte)
  return `${APPEARANCE_ARG_PREFIX}${btoa(binary)}`
}

// Never throws: without a usable argument the window keeps the fallback until the renderer's settings read.
export function decodeAppearanceArg(argv: readonly string[]): AppearanceSnapshot | null {
  const arg = argv.find((entry) => entry.startsWith(APPEARANCE_ARG_PREFIX))
  if (!arg) return null
  try {
    const binary = atob(arg.slice(APPEARANCE_ARG_PREFIX.length))
    const json = new TextDecoder().decode(Uint8Array.from(binary, (char) => char.charCodeAt(0)))
    const parsed = JSON.parse(json) as unknown
    if (!parsed || typeof parsed !== 'object') return null
    const { revision, appearance } = parsed as { revision?: unknown; appearance?: unknown }
    return {
      revision: typeof revision === 'number' && Number.isSafeInteger(revision) && revision >= 0 ? revision : 0,
      appearance: normalizeAppearance(appearance)
    }
  } catch {
    return null
  }
}
