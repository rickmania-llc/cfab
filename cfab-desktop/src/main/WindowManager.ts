import { app, BrowserWindow, screen } from 'electron'
import type { Rectangle } from 'electron'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { APP_BUNDLE_URL } from './protocol'
import type { NotificationNavigatePayload } from '../shared/ipc'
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

/**
 * Cold-open `notification:navigate` replay (RD d15-command-center R6 / QC
 * W-2 fix). When W2 is opened FRESH by a click-through, `did-finish-load`
 * fires at the page's load event -- but W2's React tree then mounts and only
 * subscribes its `notification:navigate` listener from a `useEffect` AFTER
 * first paint, so a single send on `did-finish-load` can race AHEAD of the
 * subscription and be dropped (an IPC event with no listener is silently
 * discarded). Delivering the nav a small BOUNDED number of times across that
 * mount->effect gap makes the cold-open zoom reliable. The receiver is
 * idempotent (`commandCenterStore.zoomSession` no-ops once the ref is the
 * zoomed session), so a duplicate delivery after the listener is up is
 * harmless. Bounded, never an unbounded retry.
 */
const COLD_OPEN_NAV_ATTEMPTS = 4
const COLD_OPEN_NAV_INTERVAL_MS = 150

/**
 * Owns window creation/lifecycle for both window types (RD R4):
 * - W1 Workbench (primary) and W2 Command Center (secondary), each its
 *   own renderer process (its own ~16-WebGL-context budget, grail Theme
 *   7). W1 loads `app://bundle/index.html`; W2 loads
 *   `app://bundle/command-center/index.html` (RD d15-command-center
 *   Technical Context "W2 renderer-entry reconciliation", Decision 8,
 *   reconciliation (a) -- a second electron-vite renderer input, see
 *   `electron.vite.config.ts`) -- `openOrFocus` is role-aware about which
 *   entry URL a given window role loads.
 * - The D13 webPreferences baseline applied to every window this service
 *   creates.
 * - Per-window monitor-geometry persistence: bounds are saved to a small
 *   JSON in `userData` (separate from user settings, R5) and sanity
 *   checked against `screen.getAllDisplays()` on restore, falling back to
 *   defaults if the saved monitor is gone.
 * - Per-window IPC routing substrate: window handles tracked by role so
 *   main-process services can address W1 vs W2 (`getWindow`) -- what
 *   D:6's fan-out and D:15's Command Center depend on.
 *
 * W2 is a window TYPE, not a UI in this feature -- its tile grid, zoom,
 * and waiting-sort are D:15.
 */
export class WindowManager {
  private readonly preloadPath: string
  private readonly geometryFilePath: string
  private readonly getAppearance: () => Promise<AppearanceSnapshot>
  private readonly windows = new Map<WindowRole, BrowserWindow>()
  private readonly terminalWindows = new Map<string, BrowserWindow>()
  private geometry: GeometryState = {}
  private geometryLoaded = false
  private persistSeq = 0

  constructor(options: {
    preloadPath: string
    geometryFilePath?: string
    getAppearance: () => Promise<AppearanceSnapshot>
  }) {
    this.preloadPath = options.preloadPath
    this.getAppearance = options.getAppearance
    this.geometryFilePath =
      options.geometryFilePath ?? join(app.getPath('userData'), 'window-state.json')
  }

  /** Per-window IPC routing lookup -- addresses W1 vs W2 by role. */
  getWindow(role: WindowRole): BrowserWindow | undefined {
    return this.windows.get(role)
  }

  async createWorkbench(): Promise<BrowserWindow> {
    return this.openOrFocus('workbench')
  }

  /**
   * The W2 entry point (handoff §4): opens W2, or focuses it if already
   * open. `sessionRef` (RD d14-ambient-layer R3, Coordination Pin A) is the
   * notification click-through's sender arg -- D:7's own no-arg launcher
   * (`ActivityRail`/`CommandCenterButton`) is unaffected (backward-
   * compatible): this method's signature never changes across the
   * pre-D:15-R6/post-D:15-R6 boundary, only what a truthy `sessionRef` DOES.
   *
   * D:15 R6 (this commit) supersedes the old degrade-to-
   * `focusWorkbenchAndNavigate` branch, now that W2's real click-through
   * receiver exists (`CommandCenterApp.tsx`): a `sessionRef` is delivered to
   * the COMMAND CENTER renderer (never the workbench) over the same
   * `notification:navigate` event/payload shape `focusWorkbenchAndNavigate`
   * already uses for W1 -- `CommandCenterApp.tsx` subscribes and zooms the
   * referenced tile (mirroring `App.tsx`'s `useNotificationNavigate`
   * receiver pattern for W1). `focusWorkbenchAndNavigate` itself is
   * untouched -- still the target for `'run-lifecycle'` notifications,
   * which have no session id to hand this method.
   *
   * Ordering: if W2 is already open, its renderer is already mounted and its
   * `notification:navigate` listener long since subscribed, so the event
   * sends immediately (once). If W2 was just created, `webContents.send`
   * before the page finishes loading is a silent drop (no queueing), so the
   * event waits for `did-finish-load` -- but even then the renderer's React
   * effect that subscribes the listener has not necessarily run yet, so the
   * nav is REPLAYED a small bounded number of times across that
   * mount->effect gap (QC W-2 fix -- see `replayNavigate` /
   * `COLD_OPEN_NAV_ATTEMPTS`). The receiver is idempotent, so the duplicate
   * sends after the listener is up are harmless.
   */
  async openCommandCenter(sessionRef?: string): Promise<void> {
    const existing = this.windows.get('commandCenter')
    const alreadyOpen = Boolean(existing && !existing.isDestroyed())
    const win = await this.openOrFocus('commandCenter')
    if (!sessionRef) return

    if (alreadyOpen) {
      // Renderer already mounted + subscribed -> a single immediate send lands.
      win.webContents.send('notification:navigate', { sessionRef })
      return
    }

    // Cold open (W2 created for THIS click-through): replay across the
    // renderer's mount->effect-subscribe gap so the zoom reliably lands.
    win.webContents.once('did-finish-load', () => {
      WindowManager.replayNavigate(win, { sessionRef })
    })
  }

  /**
   * Sends `notification:navigate` to a just-loaded window up to
   * `COLD_OPEN_NAV_ATTEMPTS` times, `COLD_OPEN_NAV_INTERVAL_MS` apart, so
   * the delivery survives the renderer's mount->useEffect-subscribe gap
   * (QC W-2 fix; see `COLD_OPEN_NAV_ATTEMPTS`'s doc comment). Idempotent on
   * the receiver side; stops after the attempt cap and never fires against a
   * destroyed window/webContents (e.g. the user closed W2 mid-replay).
   */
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

  /**
   * The pre-D:15 degraded click-through's main→renderer focus channel (RD
   * R3 Plan-time confirmation 2, resolved here as a dedicated
   * `notification:navigate` event): focuses W1 and hands the renderer
   * either a `sessionRef` (resume/focus that session's terminal-dock tab,
   * D:9) or an `entityRef` (open it via the shared `openEntity` dispatcher)
   * -- exactly one of the two is ever populated per call. Also the direct
   * click-through target for a `'run-lifecycle'` notification
   * (`NotificationService`), which Coordination Pin A's `sessionRef` arg
   * does not cover (a factory run has no session to hand `openCommandCenter`).
   */
  async focusWorkbenchAndNavigate(payload: NotificationNavigatePayload): Promise<void> {
    const workbench = await this.openOrFocus('workbench')
    workbench.webContents.send('notification:navigate', payload)
  }

  /**
   * Opens the pop-out terminal window for `sessionId`, or focuses the one already open. The session id rides the entry
   * URL's query string (`protocol.ts` resolves files on `pathname` only, so the bundle lookup ignores it); main validates
   * the id before this is ever called (`registerHandlers.ts`).
   */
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

  /** Session removal's window half: closes the pop-out showing `sessionId`, if any. */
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
    win.on('closed', () => {
      this.windows.delete(role)
      // Pop-outs are dependent windows: they go with the last role window, which is what keeps
      // `window-all-closed`/`before-quit` untouched while guaranteeing a pop-out never keeps the app alive.
      if (this.windows.size === 0) this.closeAllTerminalWindows()
    })

    await win.loadURL(WindowManager.entryUrl(role, WindowManager.devServerUrl()))
    return win
  }

  /** One construction path for every kind, so a pop-out inherits the role windows' security posture, show-on-ready, geometry persistence, and dev accelerators rather than re-declaring them. */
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
    win.on('close', () => {
      this.geometry[kind] = win.getBounds()
      // Best-effort geometry persistence; never let a rejected write
      // surface as an unhandled promise rejection during quit.
      this.persistGeometry().catch((err: unknown) => {
        // eslint-disable-next-line no-console
        console.error('[window-manager] failed to persist geometry:', err)
      })
    })

    // With no application menu (`main/index.ts` nulls it -- the workbench
    // owns all its chrome), the menu's free accelerators are gone too.
    // Re-wire the two dev-loop essentials in dev only; packaged builds
    // intentionally expose neither.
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
   * Under `electron-vite dev` the renderer is served by the Vite dev server (HMR + the React dev build, the only mode
   * where StrictMode's double-invoke runs); ELECTRON_RENDERER_URL is absent in packaged runs, where `app://` stays the
   * single load path. Before this branch existed, `npm run dev` silently served the last BUILT renderer from out/.
   */
  private static devServerUrl(): string | false | undefined {
    return !app.isPackaged && process.env['ELECTRON_RENDERER_URL']
  }

  /**
   * The workbench loads the app root; the other kinds load their own electron-vite renderer input's `index.html`, which
   * the packaged bundle mirrors under `out/renderer/<dir>/index.html` (served generically by `protocol.ts`). Only the
   * pop-out carries a query (its session id); the other kinds ignore it.
   */
  private static entryUrl(kind: WindowKind, devServerUrl: string | false | undefined, query = ''): string {
    if (kind === 'workbench') return devServerUrl || APP_BUNDLE_URL
    const page = kind === 'commandCenter' ? 'command-center/index.html' : `terminal-window/index.html${query}`
    return devServerUrl ? `${devServerUrl}/${page}` : APP_BUNDLE_URL.replace(/index\.html$/, page)
  }

  /**
   * The D13 `webPreferences` baseline (handoff §9 / RD R2) applied to
   * every `BrowserWindow` this service creates -- W1 and W2 alike.
   * Electron's own defaults already match this; the object is explicit
   * so it can never silently drift.
   */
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
    // Per-call unique tmp suffix: two window `close` handlers can fire
    // concurrently at quit (W1 + W2). A single shared `.tmp` path would
    // let the second `rename` throw ENOENT (the tmp was already renamed
    // away). `seq` is read synchronously (before any await) so
    // concurrent calls always get distinct suffixes.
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
