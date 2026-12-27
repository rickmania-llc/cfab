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
  /** The first subscriber for `projectId`: start watching its source root. */
  onFirstAttach: (projectId: string, root: string) => void
  onLastDetach: (projectId: string) => void
  /** Only for absolute paths: store `file:` topics are relative and the store watch serves them. */
  onFirstFileAttach?: (absolutePath: string) => void
  onLastFileDetach?: (absolutePath: string) => void
  onFirstGitAttach?: (projectId: string, root: string) => void
  onLastGitDetach?: (projectId: string) => void
}

export class SubscriptionRegistry {
  private readonly byId = new Map<string, SubscriptionEntry>()
  private readonly byTopic = new Map<string, Set<SubscriptionEntry>>()
  private readonly sourceRefCounts = new Map<string, number>()
  private readonly fileRefCounts = new Map<string, number>()
  private readonly gitRefCounts = new Map<string, number>()
  private readonly lifecycleTracked = new WeakSet<WebContents>()
  private readonly sourceHooks?: SourceWatchHooks

  constructor(sourceHooks?: SourceWatchHooks) {
    this.sourceHooks = sourceHooks
  }

  /** `opts.root` is only used by `source:` and `git:` topics, to start their watch. */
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
      // Store `file:` topics are relative and need no watch of their own.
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

  /** Sends to this topic's subscribers only; the caller calls once for each ancestor topic. */
  fanOut(topic: string, event: TopicEvent): void {
    const subscribers = this.byTopic.get(topic)
    if (!subscribers) return
    const channel = `topic:${topic}`
    for (const entry of subscribers) {
      if (entry.webContents.isDestroyed()) continue
      try {
        entry.webContents.send(channel, event)
      } catch {
        // A window mid-teardown must not stop the others from being told.
      }
    }
  }

  /** Sends to every window, whatever it subscribed to. */
  broadcastToAll(channel: string, payload: unknown): void {
    for (const win of BrowserWindow.getAllWindows()) {
      if (win.isDestroyed() || win.webContents.isDestroyed()) continue
      try {
        win.webContents.send(channel, payload)
      } catch {
        // As in `fanOut`.
      }
    }
  }

  /**
   * Releases a finished run's subscribers. One that asked to be held is skipped, so an open run monitor keeps
   * refreshing until its panel closes.
   */
  releaseTopic(topic: string): void {
    const subscribers = this.byTopic.get(topic)
    if (!subscribers) return
    for (const entry of [...subscribers]) {
      if (!entry.holdAfterTerminal) this.unsubscribe(entry.id)
    }
  }

  /** For a window that went away without unsubscribing. */
  private unsubscribeAllFor(webContents: WebContents): void {
    for (const entry of [...this.byId.values()]) {
      if (entry.webContents === webContents) this.unsubscribe(entry.id)
    }
  }

  private ensureLifecycleTracking(webContents: WebContents): void {
    if (this.lifecycleTracked.has(webContents)) return
    this.lifecycleTracked.add(webContents)
    const cleanup = (): void => this.unsubscribeAllFor(webContents)
    // `did-navigate` fires for a real page load, not for a client-side panel switch.
    webContents.once('destroyed', cleanup)
    webContents.on('did-navigate', cleanup)
  }
}
