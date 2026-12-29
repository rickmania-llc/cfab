import assert from 'node:assert/strict'
import { chmodSync, mkdirSync, mkdtempSync } from 'node:fs'
import { join } from 'node:path'
import { CliInvoker, type CliInvokerDeps } from '../../src/main/cli/CliInvoker'
import { Conversations } from '../../src/main/sessions/conversations'
import { botMenu } from '../../src/shared/bots/crew'
import type { BotLink, EarlierBots, SessionInfo, WorkRef } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { appSessions, HandClock, Lab } from './doubles'
import { a_link, aBot, HOUR, SECOND, SID, stamp, STORE, T0 } from './fixtures'
import type { Definition } from './runner'
import { putFile, withStarts } from './startLab'

const ONE = '1111111111111111'
const TWO = '2222222222222222'
const THREE = '3333333333333333'
const FOUR = '4444444444444444'
const FEATURE: WorkRef = { kind: 'feature', epic: 'store-ops', feature: 'stock-alerts' }
const EPIC: WorkRef = { kind: 'epic', epic: 'store-ops' }

const endedAt = (at: number, how = 'ended'): Record<string, unknown> => ({ ended: { at: stamp(at), how, cause: 'exit', exit_code: 0, signal: null } })
const before = (names: Record<string, unknown>, until = T0): Record<string, unknown> => ({ ...a_link(names), until: stamp(until) })
const idsOf = ({ bots }: EarlierBots): string[] => bots.map(({ bot }) => bot.id)

/** A `cfab` that writes down its arguments and answers with *words* when it refuses. */
function aCli(words?: string): { cli: CliInvoker; calls: string[][] } {
  const calls: string[][] = []
  const spawn = (async (argv: string[]) => {
    calls.push(argv)
    const body = words ? { ok: false, verb: 'sessions link', error: { code: 'PRECONDITION', message: words } } : { ok: true, verb: 'sessions link', post_cascade: { statuses: {}, files_touched: [] } }
    return { stdout: JSON.stringify(body), stderr: '', exitCode: words ? 1 : 0 }
  }) as CliInvokerDeps['spawn']
  return { cli: new CliInvoker({ getCfabDir: async () => STORE, spawn }), calls }
}

export function earlierChecks(account: ThrowawayAccount): Definition[] {
  const lab = async (records: Record<string, Record<string, unknown>>, options: ConstructorParameters<typeof Lab>[1] = {}): Promise<Lab> => {
    const made = new Lab(account, options)
    for (const [id, record] of Object.entries(records)) made.put(id, record)
    return made.begin()
  }
  const home = (): string => mkdtempSync(join(account.root, 'h'))
  const talks = (folder: string, env: Record<string, string> = {}): Conversations =>
    new Conversations({ account: { env: { HOME: folder, ...env }, uid: 0 }, clock: new HandClock() })

  return [
    ['[R9-T1] changing the work of a bot calls the CLI for each kind of work', async () => {
      const { cli, calls } = aCli()
      const made = await lab({ '3f9a1c0b7d2e4f68': {} }, { linkSession: (id, work) => cli.linkSession(id, work) })
      const works: (WorkRef | null)[] = [FEATURE, EPIC, { kind: 'roadmap', epic: 'store-ops', roadmap: 'launch' }, { kind: 'project', project: 'storefront' }, null]
      for (const work of works) assert.equal(await made.directory.relink('3f9a1c0b7d2e4f68', work), null)
      assert.deepEqual(calls, [
        ['--feature', 'store-ops/stock-alerts'], ['--epic', 'store-ops'], ['--roadmap', 'store-ops/launch'], ['--project', 'storefront'], ['--none']
      ].map((work) => ['sessions', 'link', '3f9a1c0b7d2e4f68', ...work, '--json']))
    }],
    ['[R9-T2] a refusal of the CLI comes back in words', async () => {
      const { cli } = aCli('there is no feature\n  store-ops/stock-alerts')
      const made = await lab({ [ONE]: endedAt(T0) }, { linkSession: (id, work) => cli.linkSession(id, work) })
      assert.equal(await made.directory.relink(ONE, EPIC), 'there is no feature store-ops/stock-alerts')
      assert.equal((await made.directory.listEnded())[0].link?.kind, 'feature')
    }],
    ['[R9-T3] a name with signs of a shell is passed on as one argument', async () => {
      const { cli, calls } = aCli()
      const made = await lab({ [ONE]: {} }, { linkSession: (id, work) => cli.linkSession(id, work) })
      await made.directory.relink(ONE, { kind: 'project', project: 'a; touch /tmp/x' })
      assert.deepEqual(calls, [['sessions', 'link', ONE, '--project', 'a; touch /tmp/x', '--json']])
      assert.match(String(await made.directory.relink(ONE, { kind: 'dance' } as never)), /no work/)
      assert.equal(calls.length, 1)
    }],
    ['[R9-T4] the work of a bot the app holds itself is changed in the app', () => withStarts(account, { prepare: (_, root) => putFile(join(root, 'c/cfab/sessions.off')) }, async (start) => {
      start.nextPid = 700
      await start.start({ attachment: { type: 'feature', ref: 'store-ops/cart-sync' } })
      const [{ id }] = start.registry.present()
      const workOf = async (): Promise<string | undefined> => (await start.lab.directory.list()).find((bot) => bot.id === id)?.link?.feature
      assert.equal(await workOf(), 'cart-sync')
      assert.equal(await start.lab.directory.relink(id, FEATURE), null)
      assert.equal(await workOf(), 'stock-alerts')
      assert.equal(await start.lab.directory.relink(id, null), null)
      assert.equal(await workOf(), undefined)
    })],
    ['[R9-T5] the earlier bots of a feature ended or went on to other work', async () => {
      const made = new Lab(account)
      made.put(ONE, endedAt(T0))
      made.put(TWO, { ...made.live(), link: a_link({ feature: 'cart-sync' }), earlier_links: [before({}, T0 + HOUR)] })
      made.put(THREE, { ...made.live(), earlier_links: [before({ feature: 'cart-sync' }), before({})] })
      await made.begin()
      const { bots, hasMore } = await made.directory.earlier(FEATURE)
      assert.deepEqual(bots.map(({ bot, at, how }) => [bot.id, at, how]), [[TWO, T0 + HOUR, 'moved'], [ONE, T0, 'ended']])
      assert.equal(hasMore, false)
    }],
    ['[R9-T6] a bot that was on the work twice is listed once', async () => {
      const made = await lab({ [ONE]: { ...endedAt(T0), earlier_links: [before({ did: ['create-rd'] }), before({ did: ['create-plan'] })] } })
      const { bots } = await made.directory.earlier(FEATURE)
      assert.deepEqual(bots.map(({ did }) => did), ['Wrote the RD and plan'])
    }],
    ['[R9-T7] an epic lists the bots on everything inside it', async () => {
      const made = await lab({
        [ONE]: { ...endedAt(T0), link: a_link({ kind: 'epic', feature: null }) }, [TWO]: endedAt(T0 - SECOND),
        [THREE]: { ...endedAt(T0 - 2 * SECOND), link: a_link({ kind: 'roadmap', feature: null, roadmap: 'launch' }) },
        [FOUR]: { ...endedAt(T0), link: a_link({ epic: 'checkout-v2' }) }, [SID]: { ...endedAt(T0), link: a_link({ store: '/w/other' }) }
      })
      assert.deepEqual(idsOf(await made.directory.earlier(EPIC)), [ONE, TWO, THREE])
    }],
    ['[R9-T8] an earlier bot says what it did on this work', async () => {
      const made = await lab({ [ONE]: {
        ...endedAt(T0, 'unexpected'), link: a_link({ kind: 'run', feature: 'cart-sync', run_id: 'r1', did: ['run'] }),
        earlier_links: [before({ did: ['create-rd', 'create-plan'] })]
      } })
      const [{ did, at, how }] = (await made.directory.earlier(FEATURE)).bots
      assert.deepEqual([did, at, how], ['Wrote the RD and plan', T0, 'unexpected'])
    }],
    ['[R9-T9] the latest is first and fifty are given at a time', async () => {
      const ids = Array.from({ length: 51 }, (_, at) => String(at + 10).repeat(8))
      const made = await lab(Object.fromEntries(ids.map((id, at) => [id, endedAt(T0 - at * SECOND)])))
      const pages = [await made.directory.earlier(FEATURE), await made.directory.earlier(FEATURE, 1)]
      assert.deepEqual(pages.map(idsOf), [ids.slice(0, 50), ids.slice(50)])
      assert.deepEqual(pages.map(({ hasMore }) => hasMore), [true, false])
    }],
    ['[R9-T10] a conversation of Claude Code is found by the name of its file', async () => {
      const folder = home()
      putFile(join(folder, '.claude/projects/some-folder/c-1.jsonl'), '')
      const there = talks(folder)
      assert.deepEqual([await there.isThere('claude', 'c-1'), await there.isThere('claude', 'c-2')], [true, false])
    }],
    ['[R9-T11] another configuration folder of Claude Code is used when it is set', async () => {
      const [folder, other] = [home(), home()]
      mkdirSync(join(folder, '.claude/projects'), { recursive: true })
      putFile(join(other, 'projects/x/c-3.jsonl'), '')
      assert.deepEqual([await talks(folder, { CLAUDE_CONFIG_DIR: other }).isThere('claude', 'c-3'), await talks(folder).isThere('claude', 'c-3')], [true, false])
    }],
    ['[R9-T12] a conversation of Antigravity is found by the name of its file', async () => {
      const folder = home()
      putFile(join(folder, '.gemini/antigravity-cli/conversations/c-4.db'), '')
      const there = talks(folder)
      assert.deepEqual([await there.isThere('agy', 'c-4'), await there.isThere('agy', 'c-5')], [true, false])
    }],
    ['[R9-T13] without the folder of the agent nothing is claimed', async () => {
      const conversations = talks(home())
      assert.deepEqual([await conversations.isThere('claude', 'c-1'), await conversations.isThere('agy', 'c-1'), await conversations.isThere('claude', null)], [null, null, null])
      const made = await lab({ [ONE]: { ...endedAt(T0), conversation: { id: 'c-1', earlier: [] } } }, { conversations })
      const [bot] = await made.directory.listEnded()
      assert.deepEqual([bot.isConversationThere, bot.canReopen], [null, true])
      assert.ok(botMenu(bot).some(({ key }) => key === 'reopen'))
    }],
    ['[R9-T13] a bot whose conversation is gone is not offered to be reopened', async () => {
      const folder = home()
      mkdirSync(join(folder, '.claude'))
      const made = await lab({ [ONE]: { ...endedAt(T0), conversation: { id: 'c-1', earlier: [] } } }, { conversations: talks(folder) })
      const [bot] = await made.directory.listEnded()
      assert.deepEqual([bot.isConversationThere, botMenu(bot).some(({ key }) => key === 'reopen')], [false, false])
    }],
    ['[R9-T14] the folders are listed once for many bots', async () => {
      const folder = home()
      mkdirSync(join(folder, '.claude/projects/some-folder'), { recursive: true })
      const clock = new HandClock()
      const listed: string[] = []
      const there = new Conversations({ account: { env: { HOME: folder }, uid: 0 }, clock, list: async (path) => {
        listed.push(path.slice(folder.length))
        return path.endsWith('projects') ? ['some-folder'] : ['c-1.jsonl']
      } })
      const askAll = (): Promise<unknown> => Promise.all(Array.from({ length: 40 }, (_, at) => there.isThere('claude', `c-${at}`)))
      await askAll()
      await clock.advance(9 * SECOND)
      await askAll()
      assert.deepEqual(listed, ['/.claude/projects', '/.claude/projects/some-folder'])
      await clock.advance(2 * SECOND)
      await askAll()
      assert.equal(listed.length, 4)
    }],
    ['[R9-T14] nothing is listed for bots that no screen is about to show', async () => {
      let asked = 0
      const made = await lab({ [ONE]: endedAt(T0) }, { conversations: { isThere: async () => { asked += 1; return true } } })
      made.directory.changed()
      await made.clock.advance(SECOND)
      await made.directory.list()
      assert.equal(asked, 0)
    }],
    ['[R9-T15] no conversation is opened', async () => {
      const folder = home()
      const file = join(folder, '.claude/projects/x/c-1.jsonl')
      putFile(file, 'zebra-4711')
      chmodSync(file, 0)
      assert.equal(await talks(folder).isThere('claude', 'c-1'), true)
    }],
    ['[R9-T16] reopening looks for the conversation once more', () => {
      const answers = [true, false]
      const conversations = { isThere: async () => answers.shift() ?? false }
      return withStarts(account, { lab: { conversations } }, async (start) => {
        start.lab.write(SID, { ...endedAt(T0), conversation: { id: 'c-1', earlier: [] } })
        assert.equal((await start.lab.directory.listEnded())[0].isConversationThere, true)
        assert.deepEqual(await start.lab.directory.reopen([SID]), [{ id: SID, reason: 'Its conversation is gone' }])
        assert.equal(start.terminals.length, 0)
      })
    }],
    ['[R9-T17] work that is not in the open branch is marked', async () => {
      const has = async ({ feature }: BotLink): Promise<boolean> => feature === 'stock-alerts'
      const made = new Lab(account, { hasWork: has })
      const links = { [ONE]: { feature: 'gone', title: 'Gone feature' }, [TWO]: { kind: 'epic', feature: null, title: 'Gone epic' }, [THREE]: { kind: 'roadmap', feature: null, roadmap: 'gone', title: 'Gone map' }, [FOUR]: { kind: 'project', epic: null, feature: null, project: 'gone', title: 'Gone project' }, [SID]: {} }
      for (const [id, link] of Object.entries(links)) made.put(id, { ...made.live(), link: a_link(link) })
      await made.begin()
      const found = new Map((await made.directory.list()).map(({ id, link }) => [id, [link?.title, link?.inBranch]]))
      assert.deepEqual([ONE, TWO, THREE, FOUR, SID].map((id) => found.get(id)), [
        ['Gone feature', false], ['Gone epic', false], ['Gone map', false], ['Gone project', false], ['Stock Alerts', true]
      ])
    }],
    ['[R9-T18] a change of the branch works it out again', async () => {
      let isThere = true
      const made = new Lab(account, { hasWork: async () => isThere })
      made.put(ONE, made.live())
      await made.begin()
      const seen: (boolean | undefined)[] = []
      for (const next of [false, true]) {
        made.sentAt.length = 0
        isThere = next
        made.directory.storeChanged()
        await made.clock.advance(SECOND)
        seen.push((await made.directory.list())[0].link?.inBranch)
        assert.equal(made.sentAt.length, 1)
      }
      assert.deepEqual(seen, [false, true])
    }],
    ['[R9-T4] a session of the app is told of its new work itself', async () => {
      const told: unknown[] = []
      const own: SessionInfo = aBot({ id: 'app-1', hold: 'app' })
      const made = await lab({}, { app: appSessions([own], { relink: (...given) => void told.push(given) }) })
      await made.directory.relink('app-1', { kind: 'project', project: 'storefront' })
      await made.directory.relink('app-1', null)
      assert.deepEqual(told, [['app-1', { type: 'project', ref: 'storefront' }], ['app-1', undefined]])
      assert.equal(await made.directory.relink('nobody', null), 'This bot is not known any more.')
    }]
  ]
}
