// Stands in front of both ways of holding a session and decides which view of a window is joined.

import type { WebContents } from 'electron'
import type { PixelSize, SessionAttached, SessionViewArgs, SessionViewRole, TerminalFacts } from '../../shared/ipc'
import type { HeldSessions, ViewWindow } from './held/HeldSessions'
import type { HeldView } from './held/HeldView'
import { isSize } from './held/wire'

/** What the gate needs of `SessionRegistry`. */
export interface AppViews {
  has(id: string): boolean
  attachView(id: string, webContents: WebContents, role: SessionViewRole): void
  detachView(id: string, webContents: WebContents): void
  write(id: string, webContents: WebContents, data: string): void
  resize(id: string, webContents: WebContents, cols: number, rows: number): void
  recordAck(id: string, webContents: WebContents, n: number): void
}

interface GatedView {
  key: string
  role: SessionViewRole
  window: WebContents
  isJoined: boolean
  /** Null for a session the app holds. */
  held: HeldView | null
}

/** A hidden view still measures something: with a box of zero pixels the terminal says 2 columns and 1 row. */
function isShownSize(cols: number, rows: number, px?: PixelSize): boolean {
  return isSize(cols, rows) && (px === undefined || (Array.isArray(px) && isSize(px[0], px[1])))
}

export class ViewGate {
  private readonly app: AppViews
  private readonly held: HeldSessions
  private readonly views = new Map<string, GatedView[]>()
  private readonly known = new WeakSet<WebContents>()

  constructor(app: AppViews, held: HeldSessions) {
    this.app = app
    this.held = held
  }

  /** How many windows of a held session are this app's own. */
  joined(id: string): number {
    return (this.views.get(id) ?? []).filter((view) => view.held?.isJoined).length
  }

  attach(id: string, window: WebContents, role: SessionViewRole, args?: SessionViewArgs): SessionAttached {
    const by = this.holderOf(id)
    const isTyping = role === 'interactive'
    if (by === 'helper' && isTyping && !(args && isShownSize(args.cols, args.rows, args.px))) {
      throw new Error('sessions.attach rejected: a view without a size cannot be shown')
    }
    this.watchWindow(window)
    if (args?.facts) this.held.setFacts(args.facts)
    const key = args?.key ?? ''
    const views = this.views.get(id) ?? []
    this.views.set(id, views)
    if (views.some((view) => view.window === window && view.key === key)) return { by }
    const size = args && { cols: args.cols, rows: args.rows, px: args.px }
    const held = by === 'helper' ? this.held.open(id, window as ViewWindow, role, size) : null
    views.push({ key, role, window, isJoined: false, held })
    this.decide(id, window)
    return { by }
  }

  /** Without a key every view of the window goes. */
  detach(id: string, window: WebContents, key?: string): void {
    const views = this.views.get(id) ?? []
    const isMeant = (view: GatedView): boolean => view.window === window && (key === undefined || view.key === key)
    const left = views.filter((view) => !isMeant(view))
    if (left.length > 0) this.views.set(id, left)
    else this.views.delete(id)
    for (const view of views.filter(isMeant)) {
      this.part(id, view)
      if (view.held) this.held.close(view.held)
    }
    this.decide(id, window)
  }

  write(id: string, window: WebContents, data: string): void {
    if (this.app.has(id)) return this.app.write(id, window, data)
    this.typingView(id, window)?.held?.write(data)
  }

  resize(id: string, window: WebContents, cols: number, rows: number, px?: PixelSize): void {
    if (!isShownSize(cols, rows, px)) return
    if (this.app.has(id)) return this.app.resize(id, window, cols, rows)
    this.typingView(id, window)?.held?.resize({ cols, rows, px: px ?? [0, 0] })
  }

  focus(id: string, window: WebContents, isFocused: boolean): void {
    this.typingView(id, window)?.held?.focus(isFocused)
  }

  takeControl(id: string, window: WebContents): void {
    this.typingView(id, window)?.held?.takeControl()
  }

  setFacts(facts: TerminalFacts): void {
    this.held.setFacts(facts)
  }

  drawn(id: string, window: WebContents, bytes: number): void {
    if (this.app.has(id)) return this.app.recordAck(id, window, bytes)
    this.inWindow(id, window).find((view) => view.isJoined)?.held?.drawn(bytes)
  }

  private holderOf(id: string): SessionAttached['by'] {
    if (this.app.has(id)) return 'app'
    if (!this.held.isKnown(id)) throw new Error('sessions.attach rejected: this session is not known')
    if (this.held.socketOf(id) === null) throw new Error('sessions.attach rejected: this session is not connected')
    return 'helper'
  }

  private inWindow(id: string, window: WebContents): GatedView[] {
    return (this.views.get(id) ?? []).filter((view) => view.window === window)
  }

  private typingView(id: string, window: WebContents): GatedView | undefined {
    return this.inWindow(id, window).findLast((view) => view.role === 'interactive')
  }

  /** One view per window: the newest that types, or else the newest that watches. */
  private decide(id: string, window: WebContents): void {
    const views = this.inWindow(id, window)
    const chosen = this.typingView(id, window) ?? views.at(-1)
    for (const view of views) if (view !== chosen) this.part(id, view)
    if (chosen) this.join(id, chosen)
  }

  private join(id: string, view: GatedView): void {
    if (view.isJoined) return
    view.isJoined = true
    if (view.held) view.held.join()
    else this.app.attachView(id, view.window, view.role)
  }

  private part(id: string, view: GatedView): void {
    if (!view.isJoined) return
    view.isJoined = false
    if (view.held) view.held.leave()
    else this.app.detachView(id, view.window)
  }

  private watchWindow(window: WebContents): void {
    if (this.known.has(window)) return
    this.known.add(window)
    window.once('destroyed', () => {
      for (const id of [...this.views.keys()]) this.detach(id, window)
    })
  }
}
