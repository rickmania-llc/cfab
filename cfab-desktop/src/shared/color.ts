// Color parsing for theme values (`#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`, `rgb()`, `rgba()`). DOM-free.

export interface Rgba {
  r: number
  g: number
  b: number
  a: number
}

export function parseCssColor(value: string): Rgba | null {
  const text = value.trim()
  const hex = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(text)
  if (hex) {
    const digits = hex[1].length <= 4 ? [...hex[1]].map((digit) => digit + digit).join('') : hex[1]
    const channel = (index: number): number => parseInt(digits.slice(index * 2, index * 2 + 2), 16)
    return { r: channel(0), g: channel(1), b: channel(2), a: digits.length === 8 ? channel(3) / 255 : 1 }
  }
  const rgb = /^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,\s*(\d*\.?\d+)\s*)?\)$/i.exec(text)
  if (!rgb) return null
  const [r, g, b] = [rgb[1], rgb[2], rgb[3]].map(Number)
  const a = rgb[4] === undefined ? 1 : Number(rgb[4])
  if ([r, g, b].some((channel) => channel > 255) || a > 1) return null
  return { r, g, b, a }
}

/** WCAG relative luminance of the color's RGB channels (alpha ignored). */
export function relativeLuminance({ r, g, b }: Pick<Rgba, 'r' | 'g' | 'b'>): number {
  const linear = (channel: number): number => {
    const c = channel / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
}

// 0.179 is where contrast against black equals contrast against white.
export function isLightBackground(value: string): boolean {
  const color = parseCssColor(value)
  return color !== null && relativeLuminance(color) > 0.179
}

// Monaco's defineTheme accepts only #rrggbb / #rrggbbaa; `alpha` overrides the value's own alpha.
export function toMonacoHex(value: string, alpha?: number): string {
  const color = parseCssColor(value)
  if (!color) return '#000000'
  const hex = (channel: number): string => Math.round(channel).toString(16).padStart(2, '0')
  const a = alpha ?? color.a
  return `#${hex(color.r)}${hex(color.g)}${hex(color.b)}${a < 1 ? hex(a * 255) : ''}`
}
