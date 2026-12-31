/**
 * The app themes, shared by main (window background), preload (startup CSS) and every renderer window.
 *
 * Value format rules:
 * - `background` and `terminal-bg` are opaque hex: they feed `BrowserWindow.backgroundColor` and
 *   the terminal luminance check.
 * - Every other value is `#rgb`, `#rrggbb`, `#rrggbbaa`, or `rgb()`/`rgba()` with comma-separated
 *   integer channels.
 * - No `oklch()`: Monaco and Electron cannot parse it.
 */

export type ThemeType = 'dark' | 'light'

export type ThemeSlug =
  | 'obsidian'
  | 'dracula'
  | 'nord'
  | 'gruvbox-dark'
  | 'solarized-dark'
  | 'github-light'
  | 'solarized-light'

export type ThemeColorKey =
  | 'background'
  | 'foreground'
  | 'card'
  | 'card-foreground'
  | 'primary'
  | 'primary-foreground'
  | 'secondary'
  | 'secondary-foreground'
  | 'muted'
  | 'muted-foreground'
  | 'accent'
  | 'accent-foreground'
  | 'destructive'
  | 'destructive-foreground'
  /** Words that read well in every theme, also on a tint, on a card and on the main button. */
  | 'text-strong'
  | 'text-quiet'
  | 'text-link'
  | 'text-error'
  | 'on-primary'
  | 'border'
  | 'ring'
  | 'sidebar'
  | 'sidebar-foreground'
  | 'sidebar-border'
  | 'status-success'
  | 'status-success-bg'
  | 'status-error'
  | 'status-error-bg'
  | 'status-active'
  | 'status-active-bg'
  | 'status-warning'
  | 'status-warning-bg'
  | 'status-neutral'
  | 'status-neutral-bg'
  | 'status-milestone'
  | 'status-milestone-bg'
  | 'status-planning'
  | 'status-planning-bg'
  | 'status-executed'
  | 'status-executed-bg'
  | 'status-dev-frd'
  | 'status-dev-frd-bg'
  | 'status-waiting'
  | 'status-waiting-bg'
  | 'warning'
  | 'surface-overlay'
  | 'surface-elevated'
  | 'surface-inset'
  | 'chrome-border'
  | 'terminal-bg'
  | 'terminal-fg'
  | 'terminal-cursor'
  | 'hljs-keyword'
  | 'hljs-string'
  | 'edge-rest-api'
  | 'edge-websocket'
  | 'edge-grpc'
  | 'edge-message-queue'
  | 'edge-event-stream'
  | 'edge-graphql'
  | 'edge-database'
  | 'edge-file-exchange'
  | 'edge-shared-auth'
  | 'edge-custom'
  | 'shadow'
  | 'backdrop'
  | 'scrollbar-thumb'
  | 'scrollbar-thumb-hover'

export interface Theme {
  slug: ThemeSlug
  name: string
  type: ThemeType
  colors: Record<ThemeColorKey, string>
}

/** One xterm 16-color ANSI set. */
export interface AnsiColors {
  black: string
  red: string
  green: string
  yellow: string
  blue: string
  magenta: string
  cyan: string
  white: string
  brightBlack: string
  brightRed: string
  brightGreen: string
  brightYellow: string
  brightBlue: string
  brightMagenta: string
  brightCyan: string
  brightWhite: string
}

export const DARK_ANSI: AnsiColors = {
  black: '#1e293b',
  red: '#f87171',
  green: '#4ade80',
  yellow: '#facc15',
  blue: '#60a5fa',
  magenta: '#c084fc',
  cyan: '#22d3ee',
  white: '#e2e8f0',
  brightBlack: '#475569',
  brightRed: '#fca5a5',
  brightGreen: '#86efac',
  brightYellow: '#fde047',
  brightBlue: '#93c5fd',
  brightMagenta: '#d8b4fe',
  brightCyan: '#67e8f9',
  brightWhite: '#f8fafc'
}

export const LIGHT_ANSI: AnsiColors = {
  black: '#24292f',
  red: '#cf222e',
  green: '#116329',
  yellow: '#4d2d00',
  blue: '#0969da',
  magenta: '#8250df',
  cyan: '#1b7c83',
  white: '#6e7781',
  brightBlack: '#57606a',
  brightRed: '#a40e26',
  brightGreen: '#1a7f37',
  brightYellow: '#633c01',
  brightBlue: '#218bff',
  brightMagenta: '#a475f9',
  brightCyan: '#3192aa',
  brightWhite: '#8c959f'
}

const STATUS_TOKENS = {
  'status-success': '#4ade80',
  'status-success-bg': 'rgba(34, 197, 94, 0.2)',
  'status-error': '#f87171',
  'status-error-bg': 'rgba(239, 68, 68, 0.2)',
  'status-active': '#60a5fa',
  'status-active-bg': 'rgba(59, 130, 246, 0.2)',
  'status-warning': '#fbbf24',
  'status-warning-bg': 'rgba(245, 158, 11, 0.2)',
  'status-neutral': '#9ca3af',
  'status-neutral-bg': 'rgba(107, 114, 128, 0.2)',
  'status-milestone': '#facc15',
  'status-milestone-bg': 'rgba(234, 179, 8, 0.2)',
  'status-planning': '#fb923c',
  'status-planning-bg': 'rgba(249, 115, 22, 0.2)',
  'status-executed': '#34d399',
  'status-executed-bg': 'rgba(16, 185, 129, 0.2)',
  'status-dev-frd': '#22d3ee',
  'status-dev-frd-bg': 'rgba(6, 182, 212, 0.2)'
} as const

const DARK_CHROME_TOKENS = {
  'surface-overlay': '#020205',
  'surface-elevated': '#1e293b',
  'surface-inset': '#0f172a',
  'chrome-border': '#334155',
  'terminal-bg': '#0f172a',
  'terminal-fg': '#e2e8f0',
  'terminal-cursor': '#60a5fa',
  'hljs-keyword': '#ff7b72',
  'hljs-string': '#a5d6ff'
} as const

const LIGHT_CHROME_TOKENS = {
  'surface-overlay': '#ffffff',
  'surface-elevated': '#f6f8fa',
  'surface-inset': '#f6f8fa',
  'chrome-border': '#d0d7de',
  'terminal-bg': '#1f2328',
  'terminal-fg': '#f6f8fa',
  'terminal-cursor': '#0969da',
  'hljs-keyword': '#cf222e',
  'hljs-string': '#0a3069'
} as const

const DARK_DESKTOP_TOKENS = {
  'destructive-foreground': '#fafafa',
  'status-waiting': '#f97315',
  'status-waiting-bg': 'rgba(249, 115, 21, 0.2)',
  warning: '#b7791f',
  'edge-rest-api': '#65a7fa',
  'edge-websocket': '#bc88f4',
  'edge-grpc': '#58cd78',
  'edge-message-queue': '#f99549',
  'edge-event-stream': '#f0bb3b',
  'edge-graphql': '#f072b3',
  'edge-database': '#41d2b3',
  'edge-file-exchange': '#c2c564',
  'edge-shared-auth': '#54c9e3',
  'edge-custom': '#9da5b1',
  shadow: '#000000',
  backdrop: 'rgba(0, 0, 0, 0.6)'
} as const

// Edge hues match the dark set at lower lightness so they stay legible on light canvases.
const LIGHT_DESKTOP_TOKENS = {
  'destructive-foreground': '#ffffff',
  'status-waiting': '#c2410c',
  'status-waiting-bg': 'rgba(249, 115, 21, 0.2)',
  warning: '#9a6700',
  'edge-rest-api': '#2769b7',
  'edge-websocket': '#7f4bb1',
  'edge-grpc': '#047e39',
  'edge-message-queue': '#9f5102',
  'edge-event-stream': '#856302',
  'edge-graphql': '#ab3276',
  'edge-database': '#007b66',
  'edge-file-exchange': '#6d6e04',
  'edge-shared-auth': '#097689',
  'edge-custom': '#626975',
  shadow: '#1f2328',
  backdrop: 'rgba(31, 35, 40, 0.4)'
} as const

const obsidian: Theme = {
  slug: 'obsidian',
  name: 'Obsidian',
  type: 'dark',
  colors: {
    background: '#0a0a0a',
    foreground: '#fafafa',
    card: '#171717',
    'card-foreground': '#fafafa',
    primary: '#1c69e3',
    'primary-foreground': '#0a0a0a',
    secondary: '#1e1e2e',
    'secondary-foreground': '#fafafa',
    muted: '#27272a',
    'muted-foreground': '#a1a1aa',
    accent: '#1e1e2e',
    'accent-foreground': '#fafafa',
    destructive: '#ef4444',
    border: 'rgba(255, 255, 255, 0.1)',
    'text-strong': '#fafafa',
    'text-quiet': '#a1a1aa',
    'text-link': '#7aaefc',
    'text-error': '#f87171',
    'on-primary': '#ffffff',
    ring: '#1c69e3',
    sidebar: '#0f0f14',
    'sidebar-foreground': '#fafafa',
    'sidebar-border': '#1e1e2e',
    ...STATUS_TOKENS,
    'status-success-bg': 'rgba(74, 222, 128, 0.2)',
    'status-error-bg': 'rgba(248, 113, 113, 0.2)',
    'status-active-bg': 'rgba(96, 165, 250, 0.2)',
    'status-warning-bg': 'rgba(251, 191, 36, 0.2)',
    'status-neutral-bg': 'rgba(156, 163, 175, 0.2)',
    'status-milestone-bg': 'rgba(250, 204, 21, 0.2)',
    'status-planning-bg': 'rgba(251, 146, 60, 0.2)',
    'status-executed-bg': 'rgba(52, 211, 153, 0.2)',
    'status-dev-frd-bg': 'rgba(34, 211, 238, 0.2)',
    ...DARK_CHROME_TOKENS,
    'terminal-bg': '#030303',
    'terminal-fg': '#fafafa',
    'terminal-cursor': '#1c69e3',
    ...DARK_DESKTOP_TOKENS,
    'scrollbar-thumb': 'rgba(250, 250, 250, 0.2)',
    'scrollbar-thumb-hover': 'rgba(250, 250, 250, 0.35)'
  }
}

const dracula: Theme = {
  slug: 'dracula',
  name: 'Dracula',
  type: 'dark',
  colors: {
    background: '#282a36',
    foreground: '#f8f8f2',
    card: '#282a36',
    'card-foreground': '#f8f8f2',
    primary: '#bd93f9',
    'primary-foreground': '#282a36',
    secondary: '#44475a',
    'secondary-foreground': '#f8f8f2',
    muted: '#44475a',
    'muted-foreground': '#aeb7d0',
    accent: '#44475a',
    'accent-foreground': '#f8f8f2',
    destructive: '#ff5555',
    border: '#44475a',
    'text-strong': '#f8f8f2',
    'text-quiet': '#c3cae0',
    'text-link': '#cfb0fb',
    'text-error': '#ff9a9a',
    'on-primary': '#282a36',
    ring: '#bd93f9',
    sidebar: '#21222c',
    'sidebar-foreground': '#f8f8f2',
    'sidebar-border': '#44475a',
    ...STATUS_TOKENS,
    ...DARK_CHROME_TOKENS,
    'surface-overlay': '#21222c',
    'surface-elevated': '#44475a',
    'surface-inset': '#282a36',
    'chrome-border': '#44475a',
    'terminal-bg': '#282a36',
    'terminal-fg': '#f8f8f2',
    'terminal-cursor': '#bd93f9',
    ...DARK_DESKTOP_TOKENS,
    'scrollbar-thumb': 'rgba(248, 248, 242, 0.2)',
    'scrollbar-thumb-hover': 'rgba(248, 248, 242, 0.35)'
  }
}

const nord: Theme = {
  slug: 'nord',
  name: 'Nord',
  type: 'dark',
  colors: {
    background: '#2e3440',
    foreground: '#d8dee9',
    card: '#3b4252',
    'card-foreground': '#d8dee9',
    primary: '#88c0d0',
    'primary-foreground': '#2e3440',
    secondary: '#3b4252',
    'secondary-foreground': '#d8dee9',
    muted: '#3b4252',
    'muted-foreground': '#a5aebf',
    accent: '#434c5e',
    'accent-foreground': '#d8dee9',
    destructive: '#bf616a',
    border: '#3b4252',
    'text-strong': '#eceff4',
    'text-quiet': '#c3cad8',
    'text-link': '#9fd3e2',
    'text-error': '#f5b0b5',
    'on-primary': '#2e3440',
    ring: '#88c0d0',
    sidebar: '#2e3440',
    'sidebar-foreground': '#d8dee9',
    'sidebar-border': '#3b4252',
    ...STATUS_TOKENS,
    ...DARK_CHROME_TOKENS,
    'surface-overlay': '#242933',
    'surface-elevated': '#434c5e',
    'surface-inset': '#3b4252',
    'chrome-border': '#434c5e',
    'terminal-bg': '#2e3440',
    'terminal-fg': '#d8dee9',
    'terminal-cursor': '#88c0d0',
    ...DARK_DESKTOP_TOKENS,
    'scrollbar-thumb': 'rgba(216, 222, 233, 0.2)',
    'scrollbar-thumb-hover': 'rgba(216, 222, 233, 0.35)'
  }
}

const gruvboxDark: Theme = {
  slug: 'gruvbox-dark',
  name: 'Gruvbox Dark',
  type: 'dark',
  colors: {
    background: '#282828',
    foreground: '#ebdbb2',
    card: '#3c3836',
    'card-foreground': '#ebdbb2',
    primary: '#fe8019',
    'primary-foreground': '#282828',
    secondary: '#3c3836',
    'secondary-foreground': '#ebdbb2',
    muted: '#3c3836',
    'muted-foreground': '#aea08c',
    accent: '#504945',
    'accent-foreground': '#ebdbb2',
    destructive: '#fb4934',
    border: '#504945',
    'text-strong': '#fbf1c7',
    'text-quiet': '#cbbca5',
    'text-link': '#fe9a4a',
    'text-error': '#ff9a8c',
    'on-primary': '#282828',
    ring: '#fe8019',
    sidebar: '#1d2021',
    'sidebar-foreground': '#ebdbb2',
    'sidebar-border': '#3c3836',
    ...STATUS_TOKENS,
    ...DARK_CHROME_TOKENS,
    'surface-overlay': '#1d2021',
    'surface-elevated': '#504945',
    'surface-inset': '#3c3836',
    'chrome-border': '#504945',
    'terminal-bg': '#282828',
    'terminal-fg': '#ebdbb2',
    'terminal-cursor': '#fe8019',
    ...DARK_DESKTOP_TOKENS,
    'scrollbar-thumb': 'rgba(235, 219, 178, 0.2)',
    'scrollbar-thumb-hover': 'rgba(235, 219, 178, 0.35)'
  }
}

const solarizedDark: Theme = {
  slug: 'solarized-dark',
  name: 'Solarized Dark',
  type: 'dark',
  colors: {
    background: '#002b36',
    foreground: '#839496',
    card: '#073642',
    'card-foreground': '#93a1a1',
    primary: '#268bd2',
    'primary-foreground': '#fdf6e3',
    secondary: '#073642',
    'secondary-foreground': '#839496',
    muted: '#073642',
    'muted-foreground': '#657b83',
    accent: '#073642',
    'accent-foreground': '#93a1a1',
    destructive: '#dc322f',
    border: '#073642',
    'text-strong': '#eee8d5',
    'text-quiet': '#a9b6b6',
    'text-link': '#6bb5ec',
    'text-error': '#ff9d94',
    'on-primary': '#001a21',
    ring: '#268bd2',
    sidebar: '#002b36',
    'sidebar-foreground': '#839496',
    'sidebar-border': '#073642',
    ...STATUS_TOKENS,
    ...DARK_CHROME_TOKENS,
    'surface-overlay': '#001f27',
    'surface-elevated': '#073642',
    'surface-inset': '#073642',
    'chrome-border': '#073642',
    'terminal-bg': '#002b36',
    'terminal-fg': '#93a1a1',
    'terminal-cursor': '#268bd2',
    ...DARK_DESKTOP_TOKENS,
    'scrollbar-thumb': 'rgba(131, 148, 150, 0.2)',
    'scrollbar-thumb-hover': 'rgba(131, 148, 150, 0.35)'
  }
}

const githubLight: Theme = {
  slug: 'github-light',
  name: 'GitHub Light',
  type: 'light',
  colors: {
    background: '#ffffff',
    foreground: '#1f2328',
    card: '#ffffff',
    'card-foreground': '#1f2328',
    primary: '#0969da',
    'primary-foreground': '#ffffff',
    secondary: '#f6f8fa',
    'secondary-foreground': '#1f2328',
    muted: '#f6f8fa',
    'muted-foreground': '#656d76',
    accent: '#f6f8fa',
    'accent-foreground': '#1f2328',
    destructive: '#cf222e',
    border: '#d0d7de',
    'text-strong': '#1f2328',
    'text-quiet': '#59636e',
    'text-link': '#0860c4',
    'text-error': '#b91c1c',
    'on-primary': '#ffffff',
    ring: '#0969da',
    sidebar: '#f6f8fa',
    'sidebar-foreground': '#1f2328',
    'sidebar-border': '#d0d7de',
    ...STATUS_TOKENS,
    ...LIGHT_CHROME_TOKENS,
    'status-success': '#16a34a',
    'status-error': '#dc2626',
    'status-active': '#2563eb',
    'status-warning': '#d97706',
    'status-neutral': '#4b5563',
    'status-milestone': '#ca8a04',
    'status-planning': '#ea580c',
    'status-executed': '#059669',
    'status-dev-frd': '#0891b2',
    ...LIGHT_DESKTOP_TOKENS,
    'scrollbar-thumb': 'rgba(31, 35, 40, 0.2)',
    'scrollbar-thumb-hover': 'rgba(31, 35, 40, 0.35)'
  }
}

const solarizedLight: Theme = {
  slug: 'solarized-light',
  name: 'Solarized Light',
  type: 'light',
  colors: {
    background: '#fdf6e3',
    foreground: '#586e75',
    card: '#fdf6e3',
    'card-foreground': '#586e75',
    primary: '#268bd2',
    'primary-foreground': '#fdf6e3',
    secondary: '#eee8d5',
    'secondary-foreground': '#586e75',
    muted: '#eee8d5',
    'muted-foreground': '#657b83',
    accent: '#eee8d5',
    'accent-foreground': '#586e75',
    destructive: '#dc322f',
    border: '#ddd6c1',
    'text-strong': '#073642',
    'text-quiet': '#475a61',
    'text-link': '#1a5f8f',
    'text-error': '#a8231b',
    'on-primary': '#001a21',
    ring: '#268bd2',
    sidebar: '#eee8d5',
    'sidebar-foreground': '#586e75',
    'sidebar-border': '#ddd6c1',
    ...STATUS_TOKENS,
    ...LIGHT_CHROME_TOKENS,
    'surface-overlay': '#fdf6e3',
    'surface-elevated': '#eee8d5',
    'surface-inset': '#eee8d5',
    'chrome-border': '#ddd6c1',
    'terminal-bg': '#fdf6e3',
    'terminal-fg': '#586e75',
    'terminal-cursor': '#268bd2',
    'hljs-keyword': '#cb4b16',
    'hljs-string': '#2aa198',
    'status-success': '#16a34a',
    'status-error': '#dc2626',
    'status-active': '#268bd2',
    'status-warning': '#b58900',
    'status-neutral': '#586e75',
    'status-milestone': '#b58900',
    'status-planning': '#cb4b16',
    'status-executed': '#859900',
    'status-dev-frd': '#2aa198',
    ...LIGHT_DESKTOP_TOKENS,
    'scrollbar-thumb': 'rgba(88, 110, 117, 0.2)',
    'scrollbar-thumb-hover': 'rgba(88, 110, 117, 0.35)'
  }
}

export const THEMES: Record<ThemeSlug, Theme> = {
  obsidian,
  dracula,
  nord,
  'gruvbox-dark': gruvboxDark,
  'solarized-dark': solarizedDark,
  'github-light': githubLight,
  'solarized-light': solarizedLight
}

/** Picker order. */
export const THEME_LIST: readonly Theme[] = [
  obsidian,
  dracula,
  nord,
  gruvboxDark,
  solarizedDark,
  githubLight,
  solarizedLight
]

export const DEFAULT_THEME: ThemeSlug = 'obsidian'

export function isThemeSlug(value: unknown): value is ThemeSlug {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(THEMES, value)
}
