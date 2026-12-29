import { app, BrowserWindow, screen } from 'electron'
import type { EntityRef } from '../shared/entity'
import type { Rectangle, WebContents } from 'electron'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { APP_BUNDLE_URL } from './protocol'
import { botsViewOf } from '../shared/bots/views'
import type { BotsView, NotificationNavigatePayload, ProjectFile, QuitRequestedPayload } from '../shared/ipc'
import { DEFAULT_APPEARANCE, encodeAppearanceArg, type AppearanceSnapshot } from '../shared/appearance'
import { THEMES } from '../shared/themes'
import appIcon from '../../build/icon.png?asset'

export type WindowRole = 'workbench' | 'commandCenter'

/** Everything this manager creates: the two singleton role windows plus the per-session pop-out terminal windows, which share one remembered geometry. */
export type WindowKind = WindowRole | 'terminalWindow'

type GeometryState = Partial<Record<WindowKind, Rectangle>>

const DEFAULT_SIZE: Record<WindowKind, { width: number; height: number }> = {
  workbench: { width: 1280, height: 800 },
  commandCenter: { width: 1024, height: 720 },
  terminalWindow: { width: 960, height: 600 }
}

// A page's React effect subscribes some time after the load event, and an IPC event with no listener is dropped,
// so the navigation is sent a few times. Each page ignores a repeat.
const COLD_OPEN_NAV_ATTEMPTS = 4
const COLD_OPEN_NAV_INTERVAL_MS = 150

/**
 * Creates and tracks the app's windows: the workbench, the Wall and one pop-out terminal per session.
 * Each is its own renderer process, so each has its own budget of about 16 WebGL contexts. Window positions are
 * kept in `userData`, and one whose monitor is gone is not restored.
 */
export class WindowManager {
  private readonly preloadPath: string
  private readonly geometryFilePath: string
  private readonly getAppearance: () => Promise<AppearanceSnapshot>
  private readonly onSeen?: (webContents: WebContents, isSeen: boolean) => void
  private readonly onClose?: (isLast: boolean) => boolean
  private readonly windows = new Map<WindowRole, BrowserWindow>()
  private readonly terminalWindows = new Map<string, BrowserWindow>()
  private geometry: GeometryState = {}
  private geometryLoaded = false
  private persistSeq = 0

  constructor(options: {
    preloadPath: string
    geometryFilePath?: string
    getAppearance: () => Promise<AppearanceSnapshot>
    /** A window was minimised or hidden, or is back. */
    onSeen?: (webContents: WebContents, isSeen: boolean) => void
    /** A role window wants to close; true holds it back. */
    onClose?: (isLast: boolean) => boolean
  }) {
    this.preloadPath = options.preloadPath
    this.getAppearance = options.getAppearance
    this.onSeen = options.onSeen
    this.onClose = options.onClose
    this.geometryFilePath =
      options.geometryFilePath ?? join(app.getPath('userData'), 'window-state.json')
  }

  /** Puts the question in the workbench or, without one, on the Wall. False when neither could show it. */
  askToQuit(question: QuitRequestedPayload): boolean {
    const win = [this.windows.get('workbench'), this.windows.get('commandCenter')]
      .find((each) => each && !each.isDestroyed() && !each.webContents.isDestroyed() && !each.webContents.isCrashed())
    if (!win) return false
    if (win.isMinimized()) win.restore()
    win.focus()
    win.webContents.send('quit:requested', question)
    return true
  }

  async createWorkbench(): Promise<BrowserWindow> {
    return this.openOrFocus('workbench')
  }

  /** Null while the workbench is closed. */
  workbenchContents(): WebContents | null {
    const win = this.windows.get('workbench')
    return win && !win.isDestroyed() ? win.webContents : null
  }

  /** Opens or focuses the Wall in a window of its own. */
  async openCommandCenter(): Promise<void> {
    await this.openOrFocus('commandCenter')
  }

  private static replayNavigate(win: BrowserWindow, payload: NotificationNavigatePayload): void {
    let attempt = 0
    const send = (): void => {
      if (win.isDestroyed() || win.webContents.isDestroyed()) return
      win.webContents.send('notification:navigate', payload)
      attempt += 1
      if (attempt < COLD_OPEN_NAV_ATTEMPTS) setTimeout(send, COLD_OPEN_NAV_INTERVAL_MS)
    }
    send()
  }

  /** Focuses the workbench and has it open the target: a notification about a run has no session to open. */
  async focusWorkbenchAndNavigate(payload: NotificationNavigatePayload): Promise<void> {
    const existing = this.windows.get('workbench')
    const wasOpen = Boolean(existing && !existing.isDestroyed())
    const workbench = await this.openOrFocus('workbench')
    if (wasOpen) workbench.webContents.send('notification:navigate', payload)
    else WindowManager.replayNavigate(workbench, payload)
  }

  async showWork(entityRef: EntityRef): Promise<void> {
    await this.focusWorkbenchAndNavigate({ entityRef })
  }

  async showFile(file: ProjectFile): Promise<void> {
    await this.focusWorkbenchAndNavigate({ file })
  }

  async showBots(view?: BotsView, id?: string): Promise<void> {
    await this.focusWorkbenchAndNavigate({ bots: { view: botsViewOf(view), id } })
  }

  /** Opens or focuses the pop-out for `sessionId` (already validated). `protocol.ts` ignores the URL query. */
  async openTerminalWindow(sessionId: string, title?: string): Promise<void> {
    const existing = this.terminalWindows.get(sessionId)
    if (existing && !existing.isDestroyed()) {
      existing.focus()
      return
    }

    const win = await this.createWindow('terminalWindow')
    if (title) win.setTitle(title)
    this.terminalWindows.set(sessionId, win)
    win.on('closed', () => {
      // Guarded so a stale `closed` from a window already replaced never drops its successor.
      if (this.terminalWindows.get(sessionId) === win) this.terminalWindows.delete(sessionId)
    })

    await win.loadURL(
      WindowManager.entryUrl('terminalWindow', WindowManager.devServerUrl(), `?session=${encodeURIComponent(sessionId)}`)
    )
  }

  closeTerminalWindow(sessionId: string): void {
    const win = this.terminalWindows.get(sessionId)
    if (win && !win.isDestroyed()) win.close()
  }

  private closeAllTerminalWindows(): void {
    for (const win of Array.from(this.terminalWindows.values())) {
      if (!win.isDestroyed()) win.close()
    }
  }

  private async openOrFocus(role: WindowRole): Promise<BrowserWindow> {
    const existing = this.windows.get(role)
    if (existing && !existing.isDestroyed()) {
      existing.focus()
      return existing
    }

    const win = await this.createWindow(role)
    this.windows.set(role, win)
    win.on('close', (event) => {
      if (this.onClose?.(this.windows.size === 1)) event.preventDefault()
    })
    win.on('closed', () => {
      this.windows.delete(role)
      // Pop-outs close with the last role window, so they never keep the app alive.
      if (this.windows.size === 0) this.closeAllTerminalWindows()
    })

    await win.loadURL(WindowManager.entryUrl(role, WindowManager.devServerUrl()))
    return win
  }

  /** One path for every kind, so all get the same security settings, geometry and dev shortcuts. */
  private async createWindow(kind: WindowKind): Promise<BrowserWindow> {
    await this.ensureGeometryLoaded()
    const bounds = this.resolveBounds(kind)
    const appearance = await this.initialAppearance()

    // The background paints the native canvas before any CSS; the argument lets the preload theme the first frame.
    const win = new BrowserWindow({
      ...bounds,
      // Linux falls back to this wherever no .desktop entry matches the window, which includes every dev run.
      icon: appIcon,
      show: false,
      backgroundColor: THEMES[appearance.appearance.theme].colors.background,
      webPreferences: {
        ...WindowManager.securityWebPreferences(this.preloadPath),
        additionalArguments: [encodeAppearanceArg(appearance)]
      }
    })

    win.once('ready-to-show', () => win.show())
    const tellSeen = (): void => {
      if (!win.isDestroyed()) this.onSeen?.(win.webContents, win.isVisible() && !win.isMinimized())
    }
    win.on('minimize', tellSeen)
    win.on('restore', tellSeen)
    win.on('hide', tellSeen)
    win.on('show', tellSeen)
    win.on('close', () => {
      this.geometry[kind] = win.getBounds()
      // Best-effort geometry persistence; never let a rejected write
      // surface as an unhandled promise rejection during quit.
      this.persistGeometry().catch((err: unknown) => {
        // eslint-disable-next-line no-console
        console.error('[window-manager] failed to persist geometry:', err)
      })
    })

    // The application menu is removed (`main/index.ts`), and its shortcuts with it; dev runs get two of them back.
    if (!app.isPackaged) {
      win.webContents.on('before-input-event', (_event, input) => {
        if (input.type !== 'keyDown') return
        if (input.control && input.shift && input.key.toLowerCase() === 'i') {
          win.webContents.toggleDevTools()
        } else if (input.control && !input.shift && input.key.toLowerCase() === 'r') {
          win.webContents.reload()
        }
      })
    }

    return win
  }

  /** A settings failure must never stop a window from opening, so it falls back to the default appearance. */
  private async initialAppearance(): Promise<AppearanceSnapshot> {
    try {
      return await this.getAppearance()
    } catch {
      return { revision: 0, appearance: DEFAULT_APPEARANCE }
    }
  }

  /**
   * Under `electron-vite dev` the renderer comes from the Vite server (HMR, React dev build). Without this,
   * `npm run dev` silently shows the last built renderer from `out/`. Packaged runs always load `app://`.
   */
  private static devServerUrl(): string | false | undefined {
    return !app.isPackaged && process.env['ELECTRON_RENDERER_URL']
  }

  /** The workbench loads the app root; the other kinds load their own renderer input's `index.html`. */
  private static entryUrl(kind: WindowKind, devServerUrl: string | false | undefined, query = ''): string {
    if (kind === 'workbench') return devServerUrl || APP_BUNDLE_URL
    const page = kind === 'commandCenter' ? 'command-center/index.html' : `terminal-window/index.html${query}`
    return devServerUrl ? `${devServerUrl}/${page}` : APP_BUNDLE_URL.replace(/index\.html$/, page)
  }

  /** Every window's settings. Electron's defaults already match; they are spelled out so they cannot drift. */
  static securityWebPreferences(preloadPath: string): Electron.WebPreferences {
    return {
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      preload: preloadPath
    }
  }

  private resolveBounds(kind: WindowKind): Rectangle | { width: number; height: number } {
    const saved = this.geometry[kind]
    if (!saved) return DEFAULT_SIZE[kind]

    const savedMonitorStillPresent = screen
      .getAllDisplays()
      .some((display) => rectIntersectsDisplay(saved, display.bounds))

    return savedMonitorStillPresent ? saved : DEFAULT_SIZE[kind]
  }

  private async ensureGeometryLoaded(): Promise<void> {
    if (this.geometryLoaded) return
    this.geometryLoaded = true
    try {
      const raw = await readFile(this.geometryFilePath, 'utf-8')
      this.geometry = JSON.parse(raw) as GeometryState
    } catch (err) {
      if ((err as NodeJS.ErrnoException).code !== 'ENOENT') throw err
      this.geometry = {}
    }
  }

  private async persistGeometry(): Promise<void> {
    // Two windows closing at quit write at once: on one shared tmp path the second `rename` throws ENOENT.
    const seq = this.persistSeq++
    await mkdir(dirname(this.geometryFilePath), { recursive: true })
    const tmpPath = `${this.geometryFilePath}.${seq}.tmp`
    await writeFile(tmpPath, JSON.stringify(this.geometry, null, 2), 'utf-8')
    await rename(tmpPath, this.geometryFilePath)
  }
}

function rectIntersectsDisplay(rect: Rectangle, display: Rectangle): boolean {
  return (
    rect.x < display.x + display.width &&
    rect.x + rect.width > display.x &&
    rect.y < display.y + display.height &&
    rect.y + rect.height > display.y
  )
}
