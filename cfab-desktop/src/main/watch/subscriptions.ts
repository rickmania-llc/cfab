// Per-renderer subscription registry: which webContents is subscribed to which topic, fan-out of coalesced
// events, and teardown on unsubscribe, navigation or window destroy. Also reference-counts `source:` and `git:`
// subscribers so their dedicated watchers start on first attach and stop on last detach.
import { BrowserWindow, type WebContents } from 'electron'
import { randomUUID } from 'node:crypto'
import { isAbsolute } from 'node:path'
import type { TopicEvent } from '../../shared/types/topics'

const SOURCE_TOPIC_PREFIX = 'source:'
const FILE_TOPIC_PREFIX = 'file:'
const GIT_TOPIC_PREFIX = 'git:'

interface SubscriptionEntry {
  id: string
  topic: string
  webContents: WebContents
  holdAfterTerminal: boolean
}

export interface SourceWatchHooks {
  /** The first subscriber for `projectId` just attached -- register the dedicated shallow chokidar instance. */
  onFirstAttach: (projectId: string, root: string) => void
  /** The last subscriber for `projectId` just detached -- tear the instance down. */
  onLastDetach: (projectId: string) => void
  /**
   * The first subscriber for an absolute source-file `file:{absolutePath}`
   * topic just attached -- start a targeted single-file watch (the publisher
   * for that topic; RD d13-code-panels R2 live reload). Only fires for an
   * ABSOLUTE path: store `file:` topics (planning/factory) are cfab-dir-
   * relative and are served by the always-on WatcherService, never this hook.
   */
  onFirstFileAttach?: (absolutePath: string) => void
  /** The last subscriber for that file topic just detached -- tear the targeted watch down. */
  onLastFileDetach?: (absolutePath: string) => void
  /** The first subscriber for `git:{projectId}` just attached -- start watching that root's git metadata. */
  onFirstGitAttach?: (projectId: string, root: string) => void
  onLastGitDetach?: (projectId: string) => void
}

export class SubscriptionRegistry {
  private readonly byId = new Map<string, SubscriptionEntry>()
  private readonly byTopic = new Map<string, Set<SubscriptionEntry>>()
  private readonly sourceRefCounts = new Map<string, number>()
  private readonly fileRefCounts = new Map<string, number>()
  private readonly gitRefCounts = new Map<string, number>()
  /** webContents whose destroyed/did-navigate cleanup listeners are already registered -- registered lazily, once per webContents, never duplicated across repeated subscribes. */
  private readonly lifecycleTracked = new WeakSet<WebContents>()
  private readonly sourceHooks?: SourceWatchHooks

  constructor(sourceHooks?: SourceWatchHooks) {
    this.sourceHooks = sourceHooks
  }

  /**
   * Registers a subscription for `topic` on behalf of `webContents`.
   * `opts.root` is required (and only meaningful) for a `source:{projectId}`
   * topic -- carries the CLI-resolved source root through to the
   * on-demand-watch registration hook on first attach (R1/R4).
   */
  subscribe(topic: string, webContents: WebContents, opts?: { root?: string; holdAfterTerminal?: boolean }): string {
    const id = randomUUID()
    const entry: SubscriptionEntry = { id, topic, webContents, holdAfterTerminal: opts?.holdAfterTerminal === true }
    this.byId.set(id, entry)

    let subscribers = this.byTopic.get(topic)
    if (!subscribers) {
      subscribers = new Set()
      this.byTopic.set(topic, subscribers)
    }
    subscribers.add(entry)

    this.ensureLifecycleTracking(webContents)

    if (topic.startsWith(SOURCE_TOPIC_PREFIX)) {
      const projectId = topic.slice(SOURCE_TOPIC_PREFIX.length)
      const previousCount = this.sourceRefCounts.get(projectId) ?? 0
      this.sourceRefCounts.set(projectId, previousCount + 1)
      if (previousCount === 0 && opts?.root) {
        this.sourceHooks?.onFirstAttach(projectId, opts.root)
      }
    } else if (topic.startsWith(FILE_TOPIC_PREFIX)) {
      const path = topic.slice(FILE_TOPIC_PREFIX.length)
      // Only an ABSOLUTE file path is a source file needing a targeted watch;
      // store `file:` topics (cfab-dir-relative) are the always-on
      // WatcherService's job and never get their own instance here.
      if (isAbsolute(path)) {
        const previousCount = this.fileRefCounts.get(path) ?? 0
        this.fileRefCounts.set(path, previousCount + 1)
        if (previousCount === 0) this.sourceHooks?.onFirstFileAttach?.(path)
      }
    } else if (topic.startsWith(GIT_TOPIC_PREFIX)) {
      const projectId = topic.slice(GIT_TOPIC_PREFIX.length)
      const previousCount = this.gitRefCounts.get(projectId) ?? 0
      this.gitRefCounts.set(projectId, previousCount + 1)
      if (previousCount === 0 && opts?.root) this.sourceHooks?.onFirstGitAttach?.(projectId, opts.root)
    }

    return id
  }

  /** Explicit teardown (RD R4 -- "in addition to automatic lifecycle cleanup"). No-op for an unknown/already-removed id. */
  unsubscribe(id: string): void {
    const entry = this.byId.get(id)
    if (!entry) return
    this.byId.delete(id)

    const subscribers = this.byTopic.get(entry.topic)
    subscribers?.delete(entry)
    if (subscribers && subscribers.size === 0) this.byTopic.delete(entry.topic)

    if (entry.topic.startsWith(SOURCE_TOPIC_PREFIX)) {
      const projectId = entry.topic.slice(SOURCE_TOPIC_PREFIX.length)
      const previousCount = this.sourceRefCounts.get(projectId) ?? 0
      const nextCount = Math.max(0, previousCount - 1)
      if (nextCount === 0) {
        this.sourceRefCounts.delete(projectId)
        this.sourceHooks?.onLastDetach(projectId)
      } else {
        this.sourceRefCounts.set(projectId, nextCount)
      }
    } else if (entry.topic.startsWith(FILE_TOPIC_PREFIX)) {
      const path = entry.topic.slice(FILE_TOPIC_PREFIX.length)
      if (isAbsolute(path)) {
        const previousCount = this.fileRefCounts.get(path) ?? 0
        const nextCount = Math.max(0, previousCount - 1)
        if (nextCount === 0) {
          this.fileRefCounts.delete(path)
          this.sourceHooks?.onLastFileDetach?.(path)
        } else {
          this.fileRefCounts.set(path, nextCount)
        }
      }
    } else if (entry.topic.startsWith(GIT_TOPIC_PREFIX)) {
      const projectId = entry.topic.slice(GIT_TOPIC_PREFIX.length)
      const nextCount = Math.max(0, (this.gitRefCounts.get(projectId) ?? 0) - 1)
      if (nextCount === 0) {
        this.gitRefCounts.delete(projectId)
        this.sourceHooks?.onLastGitDetach?.(projectId)
      } else {
        this.gitRefCounts.set(projectId, nextCount)
      }
    }
  }

  /**
   * Fans a coalesced event out to `topic`'s subscribers only -- callers are
   * responsible for invoking this once per topic in a classified event's
   * ancestor set (hierarchical fan-out, R1/R4). Never sends to a destroyed
   * `webContents` (R4's acceptance-critical leak/crash surface).
   */
  fanOut(topic: string, event: TopicEvent): void {
    const subscribers = this.byTopic.get(topic)
    if (!subscribers) return
    const channel = `topic:${topic}`
    for (const entry of subscribers) {
      if (entry.webContents.isDestroyed()) continue
      try {
        entry.webContents.send(channel, event)
      } catch {
        // R8: one bad subscriber (e.g. a webContents mid-teardown despite
        // `isDestroyed()` still reading false) must never break fan-out to
        // the rest, and must never crash the caller.
      }
    }
  }

  /**
   * Broadcasts to every live renderer regardless of individual topic
   * subscriptions (RD R3/R4 -- `store:reloaded`, and the `activity:entry`/
   * `cli:progress` feeds this feature also drives globally).
   */
  broadcastToAll(channel: string, payload: unknown): void {
    for (const win of BrowserWindow.getAllWindows()) {
      if (win.isDestroyed() || win.webContents.isDestroyed()) continue
      try {
        win.webContents.send(channel, payload)
      } catch {
        // R8: same defense as `fanOut` -- one bad window must never break
        // the broadcast to the rest or crash the caller.
      }
    }
  }

  /**
   * Tears down the subscribers of a run topic once the run turns terminal. A subscriber that asked to be
   * held is skipped: an open run monitor keeps refreshing until its panel disposes it, while any
   * unflagged subscriber is still released at the first terminal status, as before.
   */
  releaseTopic(topic: string): void {
    const subscribers = this.byTopic.get(topic)
    if (!subscribers) return
    for (const entry of [...subscribers]) {
      if (!entry.holdAfterTerminal) this.unsubscribe(entry.id)
    }
  }

  /** Safety-net cleanup for a `webContents` that went away without every subscription being explicitly unsubscribed first (crash, forced navigation, window destroy). */
  private unsubscribeAllFor(webContents: WebContents): void {
    for (const entry of [...this.byId.values()]) {
      if (entry.webContents === webContents) this.unsubscribe(entry.id)
    }
  }

  private ensureLifecycleTracking(webContents: WebContents): void {
    if (this.lifecycleTracked.has(webContents)) return
    this.lifecycleTracked.add(webContents)
    const cleanup = (): void => this.unsubscribeAllFor(webContents)
    // `destroyed` covers "window destroy" (W1/W2 alike); `did-navigate`
    // covers a full renderer navigation (a client-side panel switch never
    // fires this -- only an actual page load does). Explicit
    // `watch.unsubscribe` (panel close within a still-live renderer) is the
    // primary path; these are the safety net (RD R4).
    webContents.once('destroyed', cleanup)
    webContents.on('did-navigate', cleanup)
  }
}
