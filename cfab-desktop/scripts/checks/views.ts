import assert from 'node:assert/strict'
import { chmodSync, mkdirSync, readFileSync, symlinkSync, writeFileSync } from 'node:fs'
import { createServer, type Server } from 'node:net'
import { join } from 'node:path'
import { connectToSocket, isPrivateSocket } from '../../src/main/sessions/held/HelperConnection'
import { TypedInput } from '../../src/main/sessions/held/typedInput'
import { FrameReader } from '../../src/main/sessions/held/wire'
import { sizeText } from '../../src/shared/bots/botText'
import type { PixelSize } from '../../src/shared/ipc'
import { FACT_QUESTIONS, FactCollector } from '../../src/shared/terminalFacts'
import type { ThrowawayAccount } from '../throwawayAccount'
import { appSessions, Lab, settled } from './doubles'
import { aBot, protocolFile, REPO_ROOT, RULES, SECOND } from './fixtures'
import { HandWindow, rawFrame } from './madeUpHelper'
import type { Definition } from './runner'
import { aView, openView, viewArgs, type OpenView } from './viewLab'

const ONE = '1111111111111111'
const TWO = '2222222222222222'
const PASTE = ['\x1b[200~', '\x1b[201~']

/** What the page gives is text; what goes out is compared as bytes. */
function asBytes(text: string): string {
  return Buffer.from(text, 'utf8').toString('latin1')
}

function inputs(view: OpenView): string[] {
  return view.side.heard().filter(({ type }) => 'KPA'.includes(type)).map(({ type, data }) => `${type} ${data}`)
}

/** The bytes that a Python expression of constant parts gives. */
function pythonBytes(literal: string): string {
  return [...literal.matchAll(/b"((?:[^"\\]|\\.)*)"/g)].map(([, text]) =>
    text.replace(/\\x([0-9a-f]{2})|\\(.)/g, (_all, hex: string, other: string) => (hex ? String.fromCharCode(parseInt(hex, 16)) : other))).join('')
}

async function listening(path: string, mode: number): Promise<{ server: Server; taken: () => number }> {
  let taken = 0
  const server = createServer((connection) => { taken += 1; connection.destroy() })
  await new Promise<void>((resolve) => server.listen(path, resolve))
  chmodSync(path, mode)
  return { server, taken: () => taken }
}

function read(reader: TypedInput, pieces: string[]): string[][] {
  const found = pieces.flatMap((piece) => reader.feed(Buffer.from(piece, 'latin1'), 0)).concat(reader.tick(10 * SECOND))
  const joined: string[][] = []
  for (const { kind, data, answers } of found) {
    const last = joined.at(-1)
    if (last?.[0] === 'key' && kind === 'key') last[1] += data.toString('latin1')
    else joined.push([kind, data.toString('latin1'), ...(answers ? [answers] : [])])
  }
  return joined
}

export function viewChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R5-T1] a view that types opens with hello and its facts in one write', async () => {
      const view = await aView(account)
      const [hello, facts] = view.side.heard(0)
      assert.equal(view.side.writes[0].length, hello.data.length + facts.data.length + 10)
      const { t, role, client, cols, rows, px, history, any_size } = hello.message ?? { t: '' }
      assert.deepEqual({ t, role, client, cols, rows, px, history, any_size },
        { t: 'hello', role: 'drive', client: 'desktop', cols: 120, rows: 40, px: [1200, 800], history: true, any_size: false })
      assert.deepEqual(facts.message, { t: 'facts', facts: viewArgs('').facts, complete: true })
    }],
    ['[R5-T2] a tile only watches', async () => {
      const view = await aView(account, { role: 'passive' })
      const [{ role, history, any_size }] = view.side.messages('hello')
      assert.deepEqual([role, history, any_size], ['watch', false, true])
    }],
    ['[R5-T3] attaching says who holds the session, before any output', async () => {
      const lab = new Lab(account, { app: appSessions([aBot({ id: 'shell-1', agentType: 'shell', hold: 'app' })], { attachView: () => {} }) })
      const helper = lab.bot(ONE)
      await lab.begin()
      const window = new HandWindow()
      assert.deepEqual(lab.directory.attachView(ONE, window.contents, 'interactive', viewArgs('k')), { by: 'helper' })
      assert.deepEqual(window.pieces(), [])
      assert.deepEqual(lab.directory.attachView('shell-1', window.contents, 'interactive', viewArgs('k')), { by: 'app' })
      await settled()
      helper.side.output('later')
      await lab.clock.advance(20)
      assert.deepEqual(window.pieces(), ['later'])
    }],
    ['attaching says whether the app holds a shell or an agent', async () => {
      const sessions = [aBot({ id: 'shell-1', agentType: 'shell', hold: 'app' }), aBot({ id: 'agent-1', hold: 'app' })]
      const lab = new Lab(account, { app: appSessions(sessions, { attachView: () => {} }) })
      await lab.begin()
      const { contents } = new HandWindow()
      const answers = sessions.map(({ id }) => lab.directory.attachView(id, contents, 'interactive', viewArgs('k')))
      assert.deepEqual(answers, [{ by: 'app' }, { by: 'app', isAgent: true }])
    }],
    ['[R5-T4] a view waits at most one second for the facts of the terminal', async () => {
      const view = await aView(account, { args: { facts: null } })
      await view.lab.clock.advance(999)
      assert.equal(view.helper.sides.length, 0)
      await view.lab.clock.advance(1)
      assert.deepEqual(view.side.messages().map((each) => each.t).slice(0, 2), ['hello', 'focus'])
      await view.lab.clock.advance(500)
      view.lab.directory.setFacts({ attributes: '\x1b[?1;2c' })
      assert.deepEqual(view.side.messages('facts'), [{ t: 'facts', facts: { attributes: '\x1b[?1;2c' }, complete: true }])
    }],
    ['[R5-T5] a size that no view on the screen can have is refused and never sent', async () => {
      const box: PixelSize = [1200, 800]
      const sizes: [number, number, PixelSize][] = [
        [0, 40, box], [120, 0, box], [NaN, 40, box], [-1, 40, box], [120.5, 40, box], [70000, 40, box], [2, 1, [0, 0]]
      ]
      const lab = new Lab(account)
      const helper = lab.bot(ONE)
      await lab.begin()
      const window = new HandWindow()
      for (const [cols, rows, px] of sizes) {
        assert.throws(() => lab.directory.attachView(ONE, window.contents, 'interactive', viewArgs('k', { cols, rows, px })), String(cols))
      }
      await settled()
      assert.equal(helper.sides.length, 0)
      const view = await openView(lab, { id: ONE })
      for (const [cols, rows, px] of sizes) lab.directory.resize(ONE, view.window.contents, cols, rows, px)
      assert.deepEqual(view.side.messages('size'), [])
    }],
    ['[R5-T6] a socket that is not private is not connected to', async () => {
      const uid = process.getuid?.() ?? 0
      const folder = join(account.env.XDG_RUNTIME_DIR as string, 'k')
      const open = join(account.env.XDG_RUNTIME_DIR as string, 'o')
      mkdirSync(folder, { mode: 0o700 })
      mkdirSync(open)
      chmodSync(open, 0o755)
      const servers = [
        await listening(join(folder, 'good'), 0o600), await listening(join(folder, 'group'), 0o660), await listening(join(open, 'good'), 0o600)
      ]
      symlinkSync(join(folder, 'good'), join(folder, 'link'))
      writeFileSync(join(folder, 'file'), '', { mode: 0o600 })
      try {
        assert.equal(isPrivateSocket(join(folder, 'good'), uid), true)
        const wrong: [string, number][] = [
          [join(folder, 'link'), uid], [join(folder, 'file'), uid], [join(folder, 'group'), uid], [join(folder, 'good'), uid + 1], [join(open, 'good'), uid]
        ]
        for (const [socket, owner] of wrong) {
          const lab = new Lab(account, { held: { connect: connectToSocket, uid: owner, isPrivate: undefined } })
          const live = lab.live()
          lab.put(ONE, { ...live, helper: { ...(live.helper as object), socket } })
          await lab.begin()
          const window = new HandWindow()
          lab.directory.attachView(ONE, window.contents, 'interactive', viewArgs('k'))
          await lab.clock.advance(10 * SECOND)
          assert.deepEqual(window.told().map((each) => each.what), ['lost'], socket)
        }
        assert.deepEqual(servers.map((each) => each.taken()), [0, 0, 0])
      } finally {
        for (const { server } of servers) server.close()
      }
    }],
    ['[R5-T7] a bot that has no helper, or that nobody knows, cannot be attached', async () => {
      const lab = new Lab(account)
      lab.put(ONE, lab.live({ connection: 'none', helper: null }))
      await lab.begin()
      const window = new HandWindow().contents
      assert.throws(() => lab.directory.attachView(ONE, window, 'interactive', viewArgs('k')), /not connected/)
      assert.throws(() => lab.directory.attachView('ffffffffffffffff', window, 'interactive', viewArgs('k')), /not known/)
    }],
    ['[R5-T8] the size comes before the first output', async () => {
      const view = await aView(account)
      view.side.output('[120x40]')
      await view.lab.clock.advance(20)
      assert.deepEqual(view.window.order(), ['opening 120 40', '[120x40]'])
    }],
    ['[R5-T9] output, size and output keep their order whatever the joining does', async () => {
      const view = await aView(account)
      view.side.output('one')
      view.side.say('size', { cols: 100, rows: 30 })
      view.side.output('two')
      await view.lab.clock.advance(20)
      assert.deepEqual(view.window.order().slice(1), ['one', 'size 100 30', 'two'])
    }],
    ['[R5-T10] the joined output of a view that types goes out after 16 ms or at 64 KiB', async () => {
      const view = await aView(account)
      view.side.output('01234')
      view.side.output('56789')
      await view.lab.clock.advance(15)
      assert.deepEqual(view.window.pieces(), [])
      await view.lab.clock.advance(1)
      assert.deepEqual(view.window.pieces(), ['0123456789'])
      view.side.output('x'.repeat(70_000))
      assert.ok(view.window.pieces().slice(1).join('').length >= 65_536)
      await view.lab.clock.advance(16)
      assert.equal(view.window.pieces().slice(1).join('').length, 70_000)
    }],
    ['[R5-T11] frames that are cut at any byte are read whole', () => {
      const lines = protocolFile().window.filter((line) => line.from === 'helper')
      const stream = Buffer.concat(lines.map((line) => rawFrame(line.type, line.payload)))
      const reading = (...pieces: Buffer[]): string => {
        const reader = new FrameReader()
        return JSON.stringify(pieces.flatMap((piece) => reader.feed(piece)))
      }
      const whole = reading(stream)
      assert.equal((JSON.parse(whole) as unknown[]).length, lines.length)
      for (let cut = 0; cut <= stream.length; cut += 1) assert.equal(reading(stream.subarray(0, cut), stream.subarray(cut)), whole, String(cut))
    }],
    ['[R5-T12] a frame longer than 1 MiB ends the connection', async () => {
      const view = await aView(account)
      const { side } = view
      side.send(rawFrame('O', 'evil', 1_048_577))
      await view.lab.clock.advance(20)
      assert.equal(side.isClosed, true)
      assert.deepEqual(view.window.pieces(), [])
    }],
    ['[R5-T13] unknown frames and messages are passed over', async () => {
      const view = await aView(account)
      view.side.send(rawFrame('Z', '12345'))
      view.side.send(rawFrame('J', '{"t": "from_the_future"}'))
      view.side.send(rawFrame('J', 'no JSON'))
      view.side.output('ok')
      await view.lab.clock.advance(20)
      assert.deepEqual(view.window.order().slice(1), ['ok'])
      assert.equal(view.side.isClosed, false)
    }],
    ['[R5-T14] the status a connection tells never changes the bot', async () => {
      const view = await aView(account, { over: { windows: { open: 2 } } })
      const before = await view.lab.directory.list()
      view.side.say('status')
      view.side.say('windows', { open: 9 })
      await view.lab.clock.advance(SECOND)
      const [bot] = await view.lab.directory.list()
      assert.deepEqual([bot.state, bot.openElsewhere], ['idle', before[0].openElsewhere])
    }],
    ['[R5-T15] a view that reads slowly stops the reading, and catching up starts it again', async () => {
      const view = await aView(account)
      view.side.output('x'.repeat(99_999))
      await view.lab.clock.advance(20)
      assert.equal(view.side.isPaused, false)
      view.side.output('x')
      await view.lab.clock.advance(20)
      assert.equal(view.side.isPaused, true)
      view.drawn(94_999)
      assert.equal(view.side.isPaused, true)
      view.drawn(1)
      assert.equal(view.side.isPaused, false)
    }],
    ['[R5-T16] a view that is opened again does not take over the unread count of the one before', async () => {
      const view = await aView(account)
      view.side.output('x'.repeat(90_000))
      await view.lab.clock.advance(20)
      view.detach('k1')
      const next = await openView(view.lab, { window: view.window, key: 'k2' })
      next.side.output('x'.repeat(20_000))
      await view.lab.clock.advance(20)
      assert.equal(view.helper.sides.length, 2)
      assert.equal(next.side.isPaused, false)
    }],
    ['[R5-T17] keys, pastes and mouse buttons go out as typed input', async () => {
      const view = await aView(account)
      const given = ['a', PASTE.join('one line'), '\x1b[<0;10;5M']
      for (const text of given) view.type(text)
      assert.deepEqual(inputs(view), given.map((text) => `K ${text}`))
    }],
    ['[R5-T18] typed input longer than 64 KiB is cut without losing a byte', async () => {
      const view = await aView(account)
      const text = '€ä'.repeat(30_000)
      assert.equal(Buffer.byteLength(text), 150_000)
      view.type(PASTE.join(text))
      const frames = view.side.frames('K')
      assert.ok(frames.length > 1 && frames.every((data) => data.length <= 65_536))
      assert.ok(frames.join('') === asBytes(PASTE.join(text)))
    }],
    ['[R5-T19] movement, the wheel and a change of light and dark are passed on without taking control', async () => {
      const view = await aView(account)
      const given = ['\x1b[<35;10;5M', '\x1b[<64;10;5M', '\x1b[?997;1n']
      for (const text of given) view.type(text)
      assert.deepEqual(inputs(view), given.map((text) => `P ${text}`))
    }],
    ['[R5-T20] the component\'s own reports of focus are not sent', async () => {
      const view = await aView(account)
      view.type('\x1b[I')
      view.type('\x1b[O')
      await view.lab.clock.advance(2 * SECOND)
      assert.deepEqual(inputs(view), [])
    }],
    ['[R5-T21] the answer to a question that was passed on goes back as an answer', async () => {
      const view = await aView(account)
      view.side.say('ask', { kind: 'cursor', text: '\x1b[6n' })
      view.type('\x1b[3;1R')
      assert.deepEqual(inputs(view), ['A \x1b[3;1R'])
    }],
    ['[R5-T22] an answer nobody waits for is dropped', async () => {
      const view = await aView(account)
      view.type('\x1b[?62;22c')
      view.type('\x1b]11;rgb:0000/0000/0000\x07')
      await view.lab.clock.advance(2 * SECOND)
      assert.deepEqual(inputs(view), [])
    }],
    ['[R5-T23] a sequence that arrives in two pieces stays whole', async () => {
      const view = await aView(account)
      view.type('\x1b[<35;10')
      view.type(';5M')
      await view.lab.clock.advance(2 * SECOND)
      assert.deepEqual(inputs(view), ['P \x1b[<35;10;5M'])
    }],
    ['[R5-T24] a lone Escape is held for 20 ms and is then a key', async () => {
      const view = await aView(account)
      view.type('\x1b')
      await view.lab.clock.advance(19)
      assert.deepEqual(inputs(view), [])
      await view.lab.clock.advance(1)
      assert.deepEqual(inputs(view), ['K \x1b'])
    }],
    ['[R5-T25] what looks like a report inside a paste belongs to the paste', async () => {
      const view = await aView(account)
      const pieces = ['\x1b[200~one\x1b', '[Itwo\x1b[<35;1', '0;5M\x1b[201~']
      for (const piece of pieces) view.type(piece)
      assert.ok(inputs(view).every((each) => each.startsWith('K ')))
      assert.equal(view.side.frames('K').join(''), pieces.join(''))
    }],
    ['[R5-T26] the leave key of the terminal is an ordinary key in the app', async () => {
      const view = await aView(account)
      view.type('\x1c')
      assert.deepEqual(inputs(view), ['K \x1c'])
      assert.equal(view.side.isClosed, false)
    }],
    ['[R5-T27] typed input and terminal answers are sorted as the shared rules file says', () => {
      for (const { case: name, input, expected = [], answer } of RULES.typed) {
        const cuts = [...Array(input.length + 1).keys()].map((cut) => [input.slice(0, cut), input.slice(cut)])
        for (const pieces of [...cuts, [...input]]) {
          const reader = new TypedInput()
          for (const kind of expected) reader.expected.add(kind)
          assert.deepEqual(read(reader, pieces.filter(Boolean)), answer, `${name}: ${JSON.stringify(pieces)}`)
        }
      }
      for (const { case: name, replies, answer, complete } of RULES.facts) {
        const [told, heard] = [new FactCollector(), new FactCollector()]
        for (const [kind, reply] of replies) {
          told.take(kind, reply)
          heard.hear(reply)
        }
        assert.deepEqual([told.known, told.complete], [answer, complete], name)
        assert.deepEqual([heard.known, heard.complete], [answer, complete], name)
      }
    }],
    ['[R5-T28] a view that gains the focus takes control, one that loses it only says so', async () => {
      const view = await aView(account)
      const before = view.side.messages().length
      view.lab.directory.focus(view.id, view.window.contents, true)
      assert.deepEqual(view.side.messages().slice(before), [{ t: 'focus', focus: true }, { t: 'take_control' }])
      view.lab.directory.focus(view.id, view.window.contents, false)
      assert.deepEqual(view.side.messages().slice(before + 2), [{ t: 'focus', focus: false }])
    }],
    ['[R5-T29] the true focus is told right after the opening', async () => {
      const view = await aView(account)
      assert.deepEqual(view.side.messages().slice(2), [{ t: 'focus', focus: false }])
    }],
    ['[R5-T30] a question passed on is written into the view in its place in the output', async () => {
      const view = await aView(account)
      view.side.output('x')
      view.side.say('ask', { kind: 'cursor', text: '\x1b[6n' })
      view.side.output('y')
      await view.lab.clock.advance(20)
      assert.equal(view.window.pieces().join(''), 'x\x1b[6ny')
    }],
    ['[R5-T31] changed facts go to every open view', async () => {
      const lab = await new Lab(account).begin()
      const views = [await openView(lab, { id: ONE }), await openView(lab, { id: TWO })]
      const facts = { background: '\x1b]11;rgb:ffff/ffff/ffff\x1b\\' }
      lab.directory.setFacts(facts)
      for (const view of views) assert.deepEqual(view.side.messages('facts').at(-1), { t: 'facts', facts, complete: true })
    }],
    ['[R5-T32] the probe asks what the runtime asks', () => {
      const source = readFileSync(join(REPO_ROOT, 'cfab/deploy/sessions/cfab_sessions/questions.py'), 'utf8')
      const [, listed] = /^ASKED_MODES = \(([\d, ]+)\)$/m.exec(source) ?? []
      const [, first, mode, last] = /^FACT_QUESTIONS = \(([\s\S]*?)\+ b""\.join\((b"[^"]*") % mode for mode in ASKED_MODES\) \+ (b"[^"]*")\)$/m.exec(source) ?? []
      const modes = listed.split(',').map((each) => pythonBytes(mode).replace('%d', each.trim())).join('')
      assert.equal(JSON.stringify(FACT_QUESTIONS), JSON.stringify(pythonBytes(first) + modes + pythonBytes(last)))
      assert.ok(FACT_QUESTIONS.endsWith('\x1b[c'))
    }],
    ['[R5-T33] a size that did not change is not sent again', async () => {
      const view = await aView(account)
      const resize = (cols: number, rows: number, px: PixelSize): void => view.lab.directory.resize(view.id, view.window.contents, cols, rows, px)
      resize(120, 40, [1200, 800])
      resize(100, 30, [1000, 600])
      assert.deepEqual(view.side.messages('size'), [{ t: 'size', cols: 100, rows: 30, px: [1000, 600] }])
    }],
    ['[R5-T34] the list that is asked for in a session opens Crew', async () => {
      const view = await aView(account)
      view.side.say('open_list')
      assert.equal(view.lab.shows, 1)
    }],
    ['[R5-T35] a session that suspends itself is resumed', async () => {
      const view = await aView(account)
      view.side.say('suspend')
      assert.equal(view.side.messages('resume').length, 1)
    }],
    ['[R5-T36] a notice is shown as one line', async () => {
      const view = await aView(account)
      view.side.say('notice', { text: 'one line' })
      assert.deepEqual(view.window.told('notice'), [{ id: view.id, what: 'notice', text: 'one line' }])
    }],
    ['[R5-T37] the end of the agent reaches the view after its last output', async () => {
      const lab = await new Lab(account).begin()
      const left = await openView(lab, { id: ONE })
      const killed = await openView(lab, { id: TWO })
      for (const view of [left, killed]) view.side.output('bye')
      const sides = [left.side, killed.side]
      left.side.say('exit', { code: 0, signal: null, how: 'ended' })
      killed.side.say('exit', { code: null, signal: 'SIGKILL', how: 'unexpected' })
      for (const side of sides) side.breakOff()
      await lab.clock.advance(10 * SECOND)
      for (const view of [left, killed]) {
        assert.deepEqual(view.window.order().slice(1), ['bye', 'ended'])
        assert.ok(view.window.told('ended')[0].text)
        assert.equal(view.helper.sides.length, 1)
      }
      assert.match(killed.window.told('ended')[0].text ?? '', /SIGKILL/)
    }],
    ['[R5-T38] a connection that breaks while the helper lives is tried again three times', async () => {
      const view = await aView(account)
      const { clock } = view.lab
      view.helper.takes = false
      view.side.breakOff()
      const tried: number[] = []
      for (let ms = 50; ms <= 20 * SECOND; ms += 50) {
        const before = view.helper.sides.length
        await clock.advance(50)
        if (view.helper.sides.length > before) tried.push(ms)
      }
      assert.deepEqual(tried, [250, 1000, 3000])
      assert.deepEqual(view.window.told().slice(1), [{ id: view.id, what: 'lost', text: 'The connection to this bot was lost.' }])
    }],
    ['[R5-T39] a new connection that succeeds is a fresh start', async () => {
      const view = await aView(account)
      view.helper.takes = false
      view.side.breakOff()
      await view.lab.clock.advance(250)
      view.helper.takes = true
      await view.lab.clock.advance(750)
      assert.equal(view.helper.sides.length, 3)
      view.side.output('again')
      await view.lab.clock.advance(20 * SECOND)
      assert.deepEqual(view.window.order(), ['opening 120 40', 'opening 120 40', 'again'])
    }],
    ['[R5-T40] a connection that breaks because the helper is gone is not tried again', async () => {
      const view = await aView(account)
      view.lab.end(view.helper.pid)
      view.side.breakOff()
      await view.lab.clock.advance(10 * SECOND)
      assert.equal(view.helper.sides.length, 1)
      assert.deepEqual(view.window.told().slice(1).map((each) => each.text), ['Its helper stopped, and the bot with it.'])
    }],
    ['[R5-T41] letting go is said to the helper and nothing else happens to the bot', async () => {
      const view = await aView(account)
      const before = view.side.messages().length
      view.detach('k1')
      await view.lab.clock.advance(10 * SECOND)
      assert.deepEqual(view.side.messages().slice(before), [{ t: 'leave' }])
      assert.equal(view.side.isClosed, true)
      assert.equal(view.helper.sides.length, 1)
    }],
    ['[R5-T42] output goes only to the window that attached', async () => {
      const lab = await new Lab(account).begin()
      const open = await openView(lab, { id: ONE })
      const popOut = await openView(lab, { id: TWO })
      open.side.output('secret')
      await lab.clock.advance(20)
      assert.deepEqual([open.window.pieces(), popOut.window.pieces()], [['secret'], []])
    }],
    ['[R5-T43] nothing typed or shown reaches a log or an error', async () => {
      const written: string[] = []
      const before = { log: console.log, warn: console.warn, error: console.error }
      const keep = (...parts: unknown[]): void => void written.push(parts.map(String).join(' '))
      Object.assign(console, { log: keep, warn: keep, error: keep })
      try {
        const view = await aView(account)
        view.type('hunter2')
        view.side.output('token-77')
        view.helper.takes = false
        view.side.breakOff()
        await view.lab.clock.advance(10 * SECOND)
        assert.deepEqual([view.window.pieces().includes('token-77'), view.window.told('lost').length], [true, 1])
        view.type('hunter2')
        written.push(...view.window.told().map((each) => String(each.text)))
        assert.doesNotMatch(written.join('\n'), /hunter2|token-77/)
      } finally {
        Object.assign(console, before)
      }
    }],
    ['[R5-T44] for a session the app holds the new calls do nothing', async () => {
      const calls: string[] = []
      const app = appSessions([aBot({ id: 'shell-1', agentType: 'shell', hold: 'app' })], {
        attachView: () => void calls.push('attach'), write: () => void calls.push('write')
      })
      const lab = await new Lab(account, { app }).begin()
      const { contents } = new HandWindow()
      lab.directory.attachView('shell-1', contents, 'interactive', viewArgs('k'))
      lab.directory.focus('shell-1', contents, true)
      lab.directory.takeControl('shell-1', contents)
      lab.directory.setFacts({})
      assert.deepEqual(calls, ['attach'])
    }],
    ['[R5-T45] the bottom line says whose size the picture has', () => {
      assert.equal(sizeText(160, 11, false), '160 × 11')
      assert.equal(sizeText(160, 11, true), '160 × 11, the size of the smallest open window')
    }]
  ]
}
