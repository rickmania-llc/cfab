// Notifications that never hold the app up. Electron's own calls wait for the notification service without a limit, so
// the service is asked first from another process, and a slow one gets its notification from there as well.
import type { ChildProcess, SpawnOptions } from 'node:child_process'
import type { Clock } from '../sessions/held/clock'
import { NOTICE_ANSWER_COUNTS_MS, NOTICE_ANSWER_WAIT_MS, NOTICE_CLOSE_AGAIN_MS } from '../../shared/sessionLimits'
import type { SystemNotification } from './NotificationService'

export interface Words { title: string; body: string }

/** `spawn` of Node, without a shell. */
export type StartProcess = (file: string, args: string[], options: SpawnOptions) => ChildProcess

export interface SystemNoticesDeps {
  start: StartProcess
  /** Null where the system shows no notifications. Asks the service itself, so it is called only when that answers. */
  electron: (words: Words) => SystemNotification | null
  clock: Clock
  platform: NodeJS.Platform
}

export interface SystemNotices {
  make: (words: Words) => SystemNotification
  /** For a notice that outlives the app. Nothing is waited for. */
  showDetached: (title: string, body: string) => void
  /** Quitting has begun: nothing is tried again. */
  stop: () => void
}

type Answer = 'prompt' | 'late' | 'missing'

const SERVICE = 'org.freedesktop.Notifications'
const NAME = 'CFAB Desktop'
const ICON = 'cfab-desktop'
/** In seconds; long, because the service may sleep behind a locked screen. */
const PATIENT = 300

const ESCAPES: Record<string, string> = { '\\': '\\\\', "'": "\\'", '\n': '\\n', '\r': '\\r', '\t': '\\t' }

/** Writes *text* as a string of GVariant, in which `gdbus` takes its arguments. An argument cannot hold a NUL. */
export function gvariantText(text: string): string {
  // eslint-disable-next-line no-control-regex
  const escaped = Buffer.from(text).toString().replaceAll('\0', '\ufffd').replace(/[\\'\x01-\x1f\x7f-\x9f]/g, (each) =>
    ESCAPES[each] ?? `\\u${each.charCodeAt(0).toString(16).padStart(4, '0')}`)
  return `'${escaped}'`
}

function call(method: string, seconds: number, ...args: string[]): string[] {
  return ['call', '--session', '--timeout', String(seconds), '--dest', SERVICE, '--object-path', '/org/freedesktop/Notifications', '--method', `${SERVICE}.${method}`, ...args]
}

/** Each number names its type: `gdbus` would take a bare -1 for an option and refuse the whole call. */
function notifyCall({ title, body }: Words): string[] {
  // Some desktops read markup in the body, never in the title.
  const plain = body.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
  return call('Notify', PATIENT, gvariantText(NAME), 'uint32 0', gvariantText(ICON), gvariantText(title), gvariantText(plain), '@as []', '@a{sv} {}', 'int32 -1')
}

/** Asks the service whether it answers, one question at a time. An answer holds for a moment. */
class ServiceQuestion {
  private running: Promise<Answer> | null = null
  private last: { answer: Answer; at: number } | null = null
  private readonly deps: SystemNoticesDeps

  constructor(deps: SystemNoticesDeps) {
    this.deps = deps
  }

  ask(): Promise<Answer> {
    const { clock } = this.deps
    if (this.last && clock.now() - this.last.at < NOTICE_ANSWER_COUNTS_MS) return Promise.resolve(this.last.answer)
    this.running ??= this.question().then((answer) => {
      this.running = null
      this.last = { answer, at: clock.now() }
      return answer
    })
    return this.running
  }

  private question(): Promise<Answer> {
    return new Promise((resolve) => {
      let child: ChildProcess
      try {
        child = this.deps.start('gdbus', call('GetServerInformation', 1), { shell: false, stdio: 'ignore' })
      } catch {
        return resolve('missing')
      }
      // Killed at its limit, so that a stuck one never runs beside the next.
      const stop = this.deps.clock.after(NOTICE_ANSWER_WAIT_MS, () => {
        child.kill('SIGKILL')
        resolve('late')
      })
      const over = (answer: Answer): void => {
        stop()
        resolve(answer)
      }
      child.on('error', () => over('missing'))
      child.on('close', (code) => over(code === 0 ? 'prompt' : 'late'))
    })
  }
}

/** Starts a call that nobody waits for and that lives on without the app. */
function startApart(start: StartProcess, args: string[], stdout: 'ignore' | 'pipe' = 'ignore'): ChildProcess | null {
  try {
    const child = start('gdbus', args, { shell: false, detached: true, stdio: ['ignore', stdout, 'ignore'] })
    child.on('error', (error) => console.warn(`[notifications] gdbus could not be started: ${error.message}`))
    child.unref()
    return child
  } catch (error) {
    console.warn('[notifications] gdbus could not be started:', error)
    return null
  }
}

/** The number that the service gave the notification, or null. */
function numberOf(child: ChildProcess | null): Promise<string | null> {
  return new Promise((resolve) => {
    if (!child?.stdout) return resolve(null)
    let text = ''
    // Not to keep the app alive for it; `net.Socket` has this, the type of a stream does not.
    ;(child.stdout as unknown as { unref?: () => void }).unref?.()
    child.stdout.on('data', (chunk: Buffer) => { text += chunk.toString() })
    child.on('error', () => resolve(null))
    child.on('close', () => resolve(/\(uint32 (\d+),?\)/.exec(text)?.[1] ?? null))
  })
}

class SystemNotice implements SystemNotification {
  private readonly listeners: ['click' | 'close', () => void][] = []
  private isShown = false
  private isClosed = false
  private electron: SystemNotification | null = null
  private number: Promise<string | null> | null = null
  private readonly words: Words
  private readonly deps: SystemNoticesDeps
  private readonly question: ServiceQuestion
  private readonly isStopped: () => boolean

  constructor(words: Words, deps: SystemNoticesDeps, question: ServiceQuestion, isStopped: () => boolean) {
    this.words = words
    this.deps = deps
    this.question = question
    this.isStopped = isStopped
  }

  on(event: 'click' | 'close', listener: () => void): this {
    this.listeners.push([event, listener])
    this.electron?.on(event, listener)
    return this
  }

  show(): void {
    if (this.isShown) return
    this.isShown = true
    void this.question.ask().then((answer) => {
      if (this.isClosed) return
      if (answer === 'late') this.number = numberOf(startApart(this.deps.start, notifyCall(this.words), 'pipe'))
      else this.showElectrons()
    })
  }

  close(): void {
    if (this.isClosed) return
    this.isClosed = true
    if (this.electron) this.closeElectrons(this.electron)
    void this.number?.then((number) => {
      if (number !== null) startApart(this.deps.start, call('CloseNotification', PATIENT, `uint32 ${number}`))
    })
  }

  private showElectrons(): void {
    this.electron = this.deps.electron(this.words)
    for (const [event, listener] of this.listeners) this.electron?.on(event, listener)
    this.electron?.show()
  }

  private closeElectrons(notification: SystemNotification): void {
    if (this.isStopped()) return
    void this.question.ask().then((answer) => {
      if (this.isStopped()) return
      if (answer === 'late') this.deps.clock.after(NOTICE_CLOSE_AGAIN_MS, () => this.closeElectrons(notification))
      else notification.close()
    })
  }
}

export function makeSystemNotices(deps: SystemNoticesDeps): SystemNotices {
  const question = new ServiceQuestion(deps)
  let isStopped = false
  const nothing: SystemNotification = { on: () => nothing, show: () => {}, close: () => {} }
  if (deps.platform !== 'linux') {
    return {
      make: (words) => deps.electron(words) ?? nothing,
      showDetached: (title, body) => deps.electron({ title, body })?.show(),
      stop: () => {}
    }
  }
  return {
    make: (words) => new SystemNotice(words, deps, question, () => isStopped),
    showDetached: (title, body) => void startApart(deps.start, notifyCall({ title, body })),
    stop: () => { isStopped = true }
  }
}
