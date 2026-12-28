import assert from 'node:assert/strict'
import type { ChildProcess, SpawnOptions } from 'node:child_process'
import { EventEmitter } from 'node:events'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import type { SystemNotification } from '../../src/main/notifications/NotificationService'
import { gvariantText, makeSystemNotices, type SystemNotices, type Words } from '../../src/main/notifications/systemNotices'
import { HandClock, settled } from './doubles'
import type { Definition } from './runner'

const CART: Words = { title: 'Cart bot needs you', body: 'Cart sync. It has a question.' }
const QUESTION = 'org.freedesktop.Notifications.GetServerInformation'

/** A `gdbus` that ends when it is told to. */
class MadeUpCall extends EventEmitter {
  readonly stdout = new EventEmitter()
  isOver = false
  isFree = false
  readonly file: string
  readonly args: string[]
  readonly options: SpawnOptions
  readonly at: number

  constructor(file: string, args: string[], options: SpawnOptions, at: number) {
    super()
    this.file = file
    this.args = args
    this.options = options
    this.at = at
  }

  unref(): void { this.isFree = true }
  kill(): boolean { this.end(null); return true }

  end(code: number | null, text = ''): void {
    if (this.isOver) return
    this.isOver = true
    if (text) this.stdout.emit('data', Buffer.from(text))
    this.emit('close', code)
  }

  fail(code: string): void {
    this.isOver = true
    this.emit('error', Object.assign(new Error(`spawn gdbus ${code}`), { code }))
  }

  get method(): string {
    return this.args[this.args.indexOf('--method') + 1]
  }
}

class MadeUpElectronNotice extends EventEmitter {
  shows = 0
  closes = 0
  readonly words: Words

  constructor(words: Words) {
    super()
    this.words = words
  }

  show(): void { this.shows += 1 }
  close(): void { this.closes += 1 }
}

/** A desktop whose notification service answers after *answersAfter*, or never. Nothing real is started. */
export class MadeUpService {
  readonly clock = new HandClock()
  readonly calls: MadeUpCall[] = []
  readonly shown: MadeUpElectronNotice[] = []
  readonly notices: SystemNotices
  answersAfter: number | null
  /** How each start fails, or null. */
  refuses: 'throws' | 'missing' | 'code 1' | null = null
  /** What the call that shows a notification prints, and after how long. */
  prints: { text: string; code: number; after: number } | null = null
  most = 0

  constructor(answersAfter: number | null, platform: NodeJS.Platform = 'linux') {
    this.answersAfter = answersAfter
    this.notices = makeSystemNotices({
      run: (file, args, options) => this.start(file, args, options) as unknown as ChildProcess,
      electron: (words) => {
        const made = new MadeUpElectronNotice(words)
        this.shown.push(made)
        return made as unknown as SystemNotification
      },
      clock: this.clock
    }, platform)
  }

  private start(file: string, args: string[], options: SpawnOptions): MadeUpCall {
    if (this.refuses === 'throws') throw new Error('spawn EAGAIN')
    const call = new MadeUpCall(file, args, options, this.clock.now())
    this.calls.push(call)
    this.most = Math.max(this.most, this.questions.filter(({ isOver }) => !isOver).length)
    if (this.refuses === 'missing') setImmediate(() => call.fail('ENOENT'))
    else if (this.refuses === 'code 1') setImmediate(() => call.end(1))
    else if (call.method === QUESTION) {
      if (this.answersAfter !== null) this.clock.after(this.answersAfter, () => call.end(0, "('made up', 'x', '1', '1.2')\n"))
      else this.clock.after(1000, () => call.end(1))
    } else if (this.prints && call.method.endsWith('.Notify')) {
      const { text, code, after } = this.prints
      this.clock.after(after, () => call.end(code, text))
    }
    return call
  }

  of(method: string): MadeUpCall[] {
    return this.calls.filter((call) => call.method === `org.freedesktop.Notifications.${method}`)
  }

  get questions(): MadeUpCall[] {
    return this.of('GetServerInformation')
  }

  show(words = CART): SystemNotification {
    const notice = this.notices.make(words)
    notice.show()
    return notice
  }

  /** How often Electron showed something. */
  get shows(): number {
    return this.shown.reduce((sum, { shows }) => sum + shows, 0)
  }

  get closes(): number {
    return this.shown.reduce((sum, { closes }) => sum + closes, 0)
  }
}

/** What comes after the method in the call. */
const given = ({ args }: MadeUpCall): string[] => args.slice(args.indexOf('--method') + 2)

export function systemNoticeChecks(): Definition[] {
  return [
    ['[R2-T1][F2-T1] a prompt answer leads to the notification of Electron', async () => {
      const service = new MadeUpService(100)
      service.show()
      await service.clock.advance(2000)
      assert.equal(service.questions.length, 1)
      const [{ file, args }] = service.questions
      assert.deepEqual([file, ...args.slice(0, 4)], ['gdbus', 'call', '--session', '--timeout', '1'])
      assert.deepEqual(service.shown.map(({ words, shows }) => [words, shows]), [[CART, 1]])
      assert.equal(service.of('Notify').length, 0)
    }],
    ['[R2-T2][F2-T2] an answer after 499 ms is still prompt', async () => {
      const service = new MadeUpService(499)
      service.show()
      await service.clock.advance(3000)
      assert.deepEqual([service.shows, service.of('Notify').length], [1, 0])
    }],
    ['[R2-T3][F2-T3] without an answer in 500 ms the second way shows it', async () => {
      const service = new MadeUpService(null)
      service.show()
      await service.clock.advance(499)
      assert.equal(service.of('Notify').length, 0)
      await service.clock.advance(1)
      assert.deepEqual([service.of('Notify').length, service.shown.length], [1, 0])
    }],
    ['[R2-T4][F2-T4] a late answer does not show the notification a second time', async () => {
      const service = new MadeUpService(900)
      service.show()
      await service.clock.advance(2000)
      assert.deepEqual([service.of('Notify').length, service.shown.length], [1, 0])
    }],
    ['[R2-T5][F2-T5] a question that ends with an error leads to the second way, and its failure is ignored', async () => {
      const service = new MadeUpService(null)
      service.refuses = 'code 1'
      service.show()
      await settled()
      await service.clock.advance(1000)
      assert.deepEqual([service.of('Notify').length, service.shown.length], [1, 0])
    }],
    ['[R2-T6][F2-T6] without gdbus Electron\'s notification is shown', async () => {
      for (const refuses of ['missing', 'throws'] as const) {
        const service = new MadeUpService(null)
        service.refuses = refuses
        service.show()
        await settled()
        await service.clock.advance(1000)
        assert.deepEqual([service.shows, service.of('Notify').length], [1, 0], refuses)
      }
    }],
    ['a notification that was shown without gdbus is closed at once', async () => {
      for (const refuses of ['missing', 'throws'] as const) {
        const service = new MadeUpService(null)
        service.refuses = refuses
        const notice = service.show()
        await settled()
        await service.clock.advance(10_000)
        notice.close()
        await settled()
        assert.deepEqual([service.shows, service.closes, service.of('CloseNotification').length], [1, 1, 0], refuses)
      }
    }],
    ['a notification that is closed while the missing gdbus is looked for never appears', async () => {
      const service = new MadeUpService(null)
      service.refuses = 'missing'
      service.show().close()
      await settled()
      await service.clock.advance(1000)
      assert.equal(service.shown.length, 0)
    }],
    ['[R2-T7][F2-T7] on another system than Linux nothing is asked', () => {
      const service = new MadeUpService(null, 'darwin')
      service.show().close()
      assert.deepEqual([service.shows, service.closes, service.calls.length], [1, 1, 0])
    }],
    ['[R2-T8][F2-T8] show and close return at once, whatever the service does', async () => {
      const services = [new MadeUpService(100), new MadeUpService(900), new MadeUpService(null), new MadeUpService(null)]
      services[3].refuses = 'missing'
      for (const service of services) {
        const before = service.clock.now()
        service.show().close()
        assert.equal(service.clock.now(), before)
        assert.deepEqual([service.shown.length, service.calls.filter(({ isOver }) => isOver).length], [0, 0])
        await settled()
      }
    }],
    ['[R2-T9][F2-T9] the second way sends the agreed arguments without a shell', async () => {
      const service = new MadeUpService(null)
      service.show()
      await service.clock.advance(500)
      const [call] = service.of('Notify')
      assert.deepEqual([call.file, ...call.args.slice(0, 4)], ['gdbus', 'call', '--session', '--timeout', '300'])
      assert.deepEqual([call.options.shell, call.options.detached, call.isFree], [false, true, true])
      assert.deepEqual(given(call), ['\'CFAB Desktop\'', 'uint32 0', '\'cfab-desktop\'', '\'Cart bot needs you\'', '\'Cart sync. It has a question.\'', '@as []', '@a{sv} {}', 'int32 -1'])
    }],
    ['[R2-T10][F2-T10] the second way gives no hint that ties the notification to the app', async () => {
      const service = new MadeUpService(null)
      service.show()
      service.notices.showDetached('CFAB is closed.', '')
      await service.clock.advance(500)
      const calls = service.of('Notify')
      assert.equal(calls.length, 2)
      assert.equal(JSON.stringify(calls.map(({ args }) => args)).includes('desktop-entry'), false)
    }],
    ['[R2-T11][F2-T11] every text is written as a GVariant string', () => {
      const texts = ['7', '\'a\'', '-x', 'C:\\tmp', 'one\ntwo', 'a\u0001b']
      assert.deepEqual(texts.map(gvariantText), ['\'7\'', '\'\\\'a\\\'\'', '\'-x\'', '\'C:\\\\tmp\'', '\'one\\ntwo\'', '\'a\\u0001b\''])
      assert.equal(gvariantText('a\0b').includes('\0'), false)
    }],
    ['[R2-T12][F2-T12] marks in the body are replaced for the second way only', async () => {
      const words = { title: 'a <b>', body: 'x & <b>y</b>' }
      const slow = new MadeUpService(null)
      slow.show(words)
      await slow.clock.advance(500)
      assert.deepEqual(given(slow.of('Notify')[0]).slice(3, 5), ['\'a <b>\'', '\'x &amp; &lt;b&gt;y&lt;/b&gt;\''])
      const prompt = new MadeUpService(0)
      prompt.show(words)
      await prompt.clock.advance(1)
      assert.deepEqual(prompt.shown.map((each) => each.words), [words])
    }],
    ['[R2-T13][F2-T13] a notification that is closed before it was shown never appears', async () => {
      for (const answersAfter of [200, null]) {
        const service = new MadeUpService(answersAfter)
        const notice = service.show()
        await service.clock.advance(100)
        notice.close()
        await service.clock.advance(5000)
        assert.deepEqual([service.shown.length, service.of('Notify').length], [0, 0])
      }
    }],
    ['[R2-T14][F2-T14] an Electron notification is closed after a prompt answer', async () => {
      const service = new MadeUpService(100)
      const notice = service.show()
      await service.clock.advance(3000)
      notice.close()
      await service.clock.advance(99)
      assert.deepEqual([service.questions.length, service.closes], [2, 0])
      await service.clock.advance(1)
      assert.equal(service.closes, 1)
    }],
    ['[R2-T15][F2-T15] the close is tried again every 5 seconds until the service answers', async () => {
      const service = new MadeUpService(100)
      const notice = service.show()
      await service.clock.advance(3000)
      service.answersAfter = null
      notice.close()
      await service.clock.advance(10_000)
      assert.deepEqual([service.questions.length, service.closes], [3, 0])
      service.answersAfter = 100
      await service.clock.advance(10_000)
      assert.deepEqual([service.questions.length, service.closes], [4, 1])
      const times = service.questions.slice(1).map(({ at }) => at)
      for (const gap of [times[1] - times[0], times[2] - times[1]]) assert.ok(gap >= 5000 && gap <= 5500, String(gap))
    }],
    ['[R2-T16][F2-T16] the close is not tried again after quitting has begun', async () => {
      const service = new MadeUpService(100)
      const notice = service.show()
      await service.clock.advance(3000)
      service.answersAfter = null
      notice.close()
      await service.clock.advance(1000)
      service.answersAfter = 100
      service.notices.stop()
      await service.clock.advance(20_000)
      assert.deepEqual([service.questions.length, service.closes], [2, 0])
    }],
    ['[R2-T17][F2-T17] a notification of the second way is closed by its number', async () => {
      const service = new MadeUpService(null)
      service.prints = { text: '(uint32 42,)\n', code: 0, after: 100 }
      const notice = service.show()
      await service.clock.advance(1000)
      notice.close()
      await settled()
      const calls = service.of('CloseNotification')
      assert.deepEqual(calls.map((call) => [given(call), call.options.shell]), [[['uint32 42'], false]])
    }],
    ['[R2-T18][F2-T18] a number that comes late still closes the notification', async () => {
      const service = new MadeUpService(null)
      service.prints = { text: '(uint32 7,)\n', code: 0, after: 4000 }
      const notice = service.show()
      await service.clock.advance(1000)
      notice.close()
      await service.clock.advance(3000)
      assert.equal(service.of('CloseNotification').length, 0)
      await service.clock.advance(1000)
      assert.deepEqual(service.of('CloseNotification').map(given), [['uint32 7']])
    }],
    ['[R2-T19][F2-T19] without a number there is nothing to close and nothing fails', async () => {
      const service = new MadeUpService(null)
      service.prints = { text: '', code: 1, after: 100 }
      const notice = service.show()
      await service.clock.advance(1000)
      notice.close()
      await service.clock.advance(10_000)
      assert.equal(service.of('CloseNotification').length, 0)
    }],
    ['[R2-T20][F2-T20] a second close does nothing', async () => {
      const service = new MadeUpService(null)
      service.prints = { text: '(uint32 42,)\n', code: 0, after: 100 }
      const notice = service.show()
      await service.clock.advance(1000)
      notice.close()
      notice.close()
      await settled()
      assert.equal(service.of('CloseNotification').length, 1)
    }],
    ['[R2-T21][F2-T21] two notifications at once use one question', async () => {
      const service = new MadeUpService(100)
      service.show()
      service.show()
      await service.clock.advance(1000)
      assert.deepEqual([service.questions.length, service.shows], [1, 2])
    }],
    ['[R2-T22][F2-T22] the last answer holds for one second', async () => {
      const service = new MadeUpService(100)
      service.show()
      await service.clock.advance(100 + 900)
      service.show()
      await service.clock.advance(200)
      assert.deepEqual([service.questions.length, service.shows], [1, 2])
      service.show()
      await service.clock.advance(200)
      assert.deepEqual([service.questions.length, service.shows], [2, 3])
    }],
    ['[R2-T23][F2-T23] two questions never run at the same time', async () => {
      const service = new MadeUpService(null)
      const first = service.show()
      await service.clock.advance(700)
      const second = service.show()
      first.close()
      await service.clock.advance(1100)
      service.show()
      second.close()
      await service.clock.advance(5000)
      assert.equal(service.most, 1)
      assert.ok(service.questions.length > 1)
    }],
    ['[R2-T24][F2-T24] a click on Electron\'s notification still leads to the bot', async () => {
      const service = new MadeUpService(100)
      let clicks = 0
      service.show().on('click', () => { clicks += 1 })
      await service.clock.advance(200)
      service.shown[0].emit('click')
      assert.equal(clicks, 1)
    }],
    ['[R2-T25][F2-T25] the notice on quitting goes the second way at once', () => {
      const service = new MadeUpService(null)
      service.notices.showDetached('CFAB is closed. 2 bots keep running.', 'They are here when you open the app again.')
      assert.equal(service.calls.length, 1)
      const [call] = service.of('Notify')
      assert.equal(given(call)[3], '\'CFAB is closed. 2 bots keep running.\'')
      assert.deepEqual([call.options.detached, call.options.stdio, call.isFree], [true, ['ignore', 'ignore', 'ignore'], true])
    }],
    ['[R2-T37][F2-T37] the deb asks for the package that has gdbus', () => {
      const deb = readFileSync(join(process.cwd(), 'electron-builder.deb.yml'), 'utf8')
      const check = readFileSync(join(process.cwd(), '../packaging/tests/deb-check.sh'), 'utf8')
      const asked = /^ {2}depends:\n((?: {4}.*\n)+)/m.exec(deb)?.[1].split('\n').filter((line) => line.startsWith('    - ')).map((line) => line.slice(6).replaceAll(' ', ''))
      const compared = /^DEPENDS=\((.*)\)$/m.exec(check)?.[1].split(' ').map((name) => name.replaceAll('\'', ''))
      assert.ok(asked?.includes('libglib2.0-bin'))
      assert.deepEqual(asked, compared)
    }]
  ]
}
