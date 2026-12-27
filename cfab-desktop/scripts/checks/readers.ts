import assert from 'node:assert/strict'
import { chmodSync, mkdirSync, mkdtempSync, readdirSync, symlinkSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { SessionInfo } from '../../src/shared/ipc'
import { howItEnded, makeName } from '../../src/shared/bots/botText'
import { privacyFault, resolvePlaces } from '../../src/main/sessions/held/places'
import { Processes } from '../../src/main/sessions/held/processes'
import { botOfRecord, isLive, madeNameOf, parseRecord, type SessionRecordFile } from '../../src/main/sessions/held/record'
import type { ThrowawayAccount } from '../throwawayAccount'
import { a_link, aRecord, CONTEXT, readmeRecord, RULES, SID, STORE, writeProcess } from './fixtures'
import type { Definition } from './runner'

const UID = process.getuid?.() ?? 0

function read(record: Record<string, unknown>): SessionRecordFile | null {
  return parseRecord(JSON.stringify(record), SID)
}

function readable(record: Record<string, unknown>): SessionRecordFile {
  const found = read(record)
  assert.ok(found, 'the record is readable')
  return found
}

function linked(names: Record<string, unknown>, over: Record<string, unknown> = {}) {
  const link = { ...a_link(), epic: undefined, feature: undefined, ...names }
  return botOfRecord(aRecord({ link, ...over }), CONTEXT)
}

export function readerChecks(account: ThrowawayAccount): Definition[] {
  const folder = (): string => mkdtempSync(join(account.root, 't'))
  const privateFolder = (path: string, mode = 0o700): string => {
    mkdirSync(path, { recursive: true })
    chmodSync(path, mode)
    return path
  }
  const processes = (): Processes => new Processes(account.proc)
  return [
    ['[R2-T6] each XDG variable that is set decides its own place', () => {
      const root = folder()
      const runtime = privateFolder(join(root, 'r'))
      const env = { HOME: '/h', XDG_STATE_HOME: '/s', XDG_DATA_HOME: '/d', XDG_CONFIG_HOME: '/c', XDG_RUNTIME_DIR: runtime }
      const places = resolvePlaces({ env, uid: UID, systemRuntimeRoot: root })
      assert.equal(places.records, '/s/cfab/sessions/records')
      assert.equal(places.data, '/d/cfab/sessions')
      assert.equal(places.runtime, join(runtime, 'cfab/sessions'))
      assert.equal(places.off, '/c/cfab/sessions.off')
    }],
    ['[R2-T7] an XDG variable that is unset and one that is empty give the same default below HOME', () => {
      const empty = { XDG_STATE_HOME: '', XDG_DATA_HOME: '', XDG_CONFIG_HOME: '' }
      for (const more of [{}, empty]) {
        const places = resolvePlaces({ env: { HOME: '/h', ...more }, uid: UID, systemRuntimeRoot: '/none' })
        assert.deepEqual([places.state, places.data, places.config],
          ['/h/.local/state/cfab/sessions', '/h/.local/share/cfab/sessions', '/h/.config/cfab'])
      }
    }],
    ['[R2-T8] a runtime directory that is missing, not private or someone else\'s is passed over for the system\'s own', () => {
      const root = folder()
      const open = privateFolder(join(root, 'open'), 0o755)
      // Root's own folder stands in for another user's, which a test cannot make.
      for (const [runtime, uid] of [[join(root, 'missing'), UID], [open, UID], ['/root', UID]] as const) {
        const own = privateFolder(join(root, 'system', String(uid)))
        const places = resolvePlaces({ env: { HOME: '/h', XDG_RUNTIME_DIR: runtime }, uid, systemRuntimeRoot: join(root, 'system') })
        assert.equal(places.runtime, join(own, 'cfab/sessions'))
      }
    }],
    ['[R2-T9] with no private runtime directory at all the live folder of the state directory is used', () => {
      const places = resolvePlaces({ env: { HOME: '/h' }, uid: UID, systemRuntimeRoot: join(folder(), 'none') })
      assert.equal(places.runtime, '/h/.local/state/cfab/sessions/live')
    }],
    ['[R2-T10] working out the places creates no directory', () => {
      const home = folder()
      resolvePlaces({ env: { HOME: home }, uid: UID, systemRuntimeRoot: join(home, 'none') })
      assert.deepEqual(readdirSync(home), [])
    }],
    ['[R2-T11] a process with the same number, start time and boot ID is alive', () => {
      writeProcess(account.proc, { pid: 4242, start: 987654 })
      assert.equal(processes().isAlive({ pid: 4242, start: 987654, boot: 'boot-a' }), true)
    }],
    ['[R2-T12] a process whose number was given to another one, or that belongs to another boot, is gone', () => {
      writeProcess(account.proc, { pid: 4242, start: 987654 })
      assert.equal(processes().isAlive({ pid: 4242, start: 987653, boot: 'boot-a' }), false)
      assert.equal(processes().isAlive({ pid: 4242, start: 987654, boot: 'boot-b' }), false)
    }],
    ['[R2-T13] a process that has ended and was not collected yet is gone', () => {
      for (const state of ['Z', 'X']) {
        writeProcess(account.proc, { pid: 4242, start: 987654, state })
        assert.equal(processes().isAlive({ pid: 4242, start: 987654, boot: 'boot-a' }), false, state)
      }
    }],
    ['[R2-T14] a missing process and a number that is none are gone without an error', () => {
      writeProcess(account.proc, { pid: 4242, start: 987654 })
      for (const pid of [9999, 0, -1, '4242', undefined]) {
        assert.equal(processes().isAlive({ pid, start: 987654, boot: 'boot-a' }), false, String(pid))
      }
      assert.equal(processes().isAlive(null), false)
    }],
    ['[R2-T15] a program name with spaces and brackets does not shift the facts of a process', () => {
      writeProcess(account.proc, { pid: 77, parent: 70, start: 500, name: 'a) S 1 (b' })
      assert.deepEqual(processes().facts(77), { parent: 70, state: 'S', start: 500 })
    }],
    ['[R2-T16] a held session lives by its helper and a not connected one by its agent', () => {
      writeProcess(account.proc, { pid: 4240, start: 987650 })
      const agent = { name: 'claude', pid: 4299, start: 987654, boot: 'boot-a' }
      assert.equal(isLive(aRecord({ agent }), processes()), true)
      assert.equal(isLive(aRecord({ agent, connection: 'not_connected', helper: null }), processes()), false)
    }],
    ['[R2-T17] the record of the README is read whole', () => {
      const found = readable(readmeRecord())
      assert.deepEqual([found.name, found.type, found.link?.feature, found.status?.state, found.status?.kind],
        ['Alerts planner', 'planner', 'stock-alerts', 'waiting', 'permission'])
      assert.equal(found.conversation?.earlier?.length, 1)
      assert.deepEqual(found.link?.did, ['create-rd'])
      assert.equal(found.earlier_types?.length, 1)
    }],
    ['[R2-T18] a key nobody knows changes nothing in what is read', () => {
      const plain = readmeRecord()
      const more = { ...plain, future_key: { a: 1 }, status: { ...(plain.status as object), future: 7 } }
      assert.deepEqual(botOfRecord(readable(more), CONTEXT), botOfRecord(readable(plain), CONTEXT))
    }],
    ['[R2-T19] each key but the id may be missing, and counts as absent', () => {
      for (const key of Object.keys(readmeRecord()).filter((each) => each !== 'id')) {
        const record = readmeRecord()
        delete record[key]
        const found = readable(record)
        assert.equal((found as unknown as Record<string, unknown>)[key], undefined, key)
        botOfRecord(found, CONTEXT)
      }
    }],
    ['[R2-T20] a value of the wrong kind makes a record of this version unreadable, at every place that is checked', () => {
      const wrong: [string, unknown][] = [
        ['given_name', 5], ['agent', []], ['helper', 'x'], ['conversation', []], ['conversation.earlier', 'x'],
        ['start_options', []], ['start_options.args', 'x'], ['start_options.env', []], ['status', 'idle'],
        ['status.state', 3], ['status.kind', 3], ['windows', 2], ['ended', 'x'], ['link', []], ['link.did', 'x'],
        ['earlier_types', {}], ['earlier_links', {}], ['earlier_runs', {}]
      ]
      for (const [place, value] of wrong) {
        const record = readmeRecord()
        const [outer, inner] = place.split('.')
        if (inner) (record[outer] as Record<string, unknown>)[inner] = value
        else record[outer] = value
        assert.equal(read(record), null, place)
      }
    }],
    ['[R2-T21] null at a checked place reads like a missing key', () => {
      const found = readable({ ...readmeRecord(), given_name: null, helper: null, link: null, ended: null })
      const bot = botOfRecord(found, CONTEXT)
      assert.deepEqual([found.given_name ?? undefined, found.helper ?? undefined, bot.link, bot.ended],
        [undefined, undefined, undefined, undefined])
    }],
    ['[R2-T22] a record of a higher version loses only the values it states differently', () => {
      const record = readmeRecord()
      const found = readable({ ...record, record_version: 2, status: { ...(record.status as object), state: 3 } })
      assert.deepEqual([found.name, found.link?.feature, found.status?.state], ['Alerts planner', 'stock-alerts', undefined])
    }],
    ['[R2-T23] a file that is no whole JSON object is unreadable', () => {
      for (const text of ['', '{"id": ', '[1, 2]', 'null']) assert.equal(parseRecord(text, SID), null, text)
    }],
    ['[R2-T24] a record with another id inside than its file\'s name is unreadable', () => {
      assert.equal(parseRecord(JSON.stringify({ ...readmeRecord(), id: '2222222222222222' }), '1111111111111111'), null)
    }],
    ['[R2-T25] the fields of a held record become the fields of a bot', () => {
      const bot = botOfRecord(readable({
        ...readmeRecord(), started_at: '2026-12-26T10:00:00Z', registered_at: '2026-12-26T10:00:05Z', folder: '/w/storefront'
      }), CONTEXT)
      assert.deepEqual([bot.id, bot.name, bot.cwd, bot.hold], [SID, 'Alerts planner', '/w/storefront', 'helper'])
      assert.deepEqual([bot.spawnedAt, bot.place], [Date.parse('2026-12-26T10:00:00Z'), Date.parse('2026-12-26T10:00:05Z')])
      assert.deepEqual([bot.job, bot.agentType, bot.client, bot.report, bot.statusFrom],
        ['planner', 'planner', 'claude', 'blocked', 'agent'])
    }],
    ['[R2-T26] each status of a record has its own state in the app', () => {
      const stateOf = (over: Record<string, unknown>): SessionInfo['state'] => botOfRecord(aRecord(over), CONTEXT).state
      const states = ['working', 'waiting', 'idle', 'ended'].map((state) => stateOf({
        status: { state }, ended: state === 'ended' ? { at: '2026-12-26T10:00:00Z', how: 'ended', cause: 'exit' } : null
      }))
      assert.deepEqual([...states, stateOf({ connection: 'not_connected', helper: null, status: { state: 'unknown' } })],
        ['running', 'waiting-for-input', 'idle', 'exited', 'not-connected'])
    }],
    ['[R2-T27] a record without a type is a bot without a job', () => {
      const bot = botOfRecord(aRecord({ type: null, agent: { name: 'agy' } }), CONTEXT)
      assert.deepEqual([bot.job, bot.agentType, bot.client], [null, 'agent', 'agy'])
    }],
    ['[R2-T28] a bot can be reopened only when its conversation is known', () => {
      assert.equal(botOfRecord(aRecord({ conversation: { id: 'c-1' } }), CONTEXT).canReopen, true)
      assert.equal(botOfRecord(aRecord({ conversation: { id: null } }), CONTEXT).canReopen, false)
    }],
    ['[R2-T29] a link of each kind names its work and its attachment', () => {
      const bots = [
        linked({ kind: 'epic', epic: 'store-ops' }),
        linked({ kind: 'feature', epic: 'store-ops', feature: 'stock-alerts' }),
        linked({ kind: 'roadmap', epic: 'store-ops', roadmap: 'launch' }),
        linked({ kind: 'project', project: 'storefront' }),
        linked({ kind: 'run', run_id: '0a1b2c3d', epic: 'store-ops', feature: 'stock-alerts' })
      ]
      assert.deepEqual(bots.map((bot) => bot.link?.kind), ['epic', 'feature', 'roadmap', 'project', 'run'])
      assert.deepEqual(bots.map((bot) => bot.attachment), [
        { type: 'epic', ref: 'store-ops' }, { type: 'feature', ref: 'store-ops/stock-alerts' },
        { type: 'roadmap', ref: 'store-ops/launch' }, { type: 'project', ref: 'storefront' },
        { type: 'feature', ref: 'store-ops/stock-alerts' }
      ])
      assert.deepEqual(bots.map((bot) => bot.epicSlug), ['store-ops', 'store-ops', 'store-ops', null, 'store-ops'])
    }],
    ['[R2-T30] a run link without a known feature has no attachment', () => {
      const bot = linked({ kind: 'run', run_id: '0a1b2c3d' })
      assert.deepEqual([bot.link?.runId, bot.attachment, bot.epicSlug], ['0a1b2c3d', undefined, null])
    }],
    ['[R2-T31] the same store written differently is still here', () => {
      for (const store of ['/h/.cfab/', '/h/x/../.cfab']) {
        assert.equal(linked({ epic: 'store-ops', feature: 'stock-alerts', store }).link?.here, true, store)
      }
    }],
    ['[R2-T32] work in another store gets neither attachment nor epic', () => {
      const bot = linked({ epic: 'store-ops', feature: 'stock-alerts', store: '/h/other' })
      assert.deepEqual([bot.link?.here, bot.attachment, bot.epicSlug, bot.link?.title], [false, undefined, null, 'Stock Alerts'])
    }],
    ['[R2-T33] stores are compared as configured, never by what a link leads to', () => {
      const root = folder()
      privateFolder(join(root, 'main'))
      symlinkSync(join(root, 'main'), join(root, 'store'))
      const record = aRecord({ link: a_link({ store: join(root, 'main') }) })
      assert.equal(botOfRecord(record, { ...CONTEXT, store: join(root, 'store') }).link?.here, false)
    }],
    ['[R2-T34] the epic\'s title is its slug when the store does not know it, and a link without a title says null', () => {
      const known = linked({ epic: 'store-ops', feature: 'stock-alerts' })
      const unknown = linked({ epic: 'cart-lab', feature: 'cart-sync', title: undefined })
      assert.deepEqual([known.link?.epicTitle, unknown.link?.epicTitle, unknown.link?.title], ['Store Ops', 'cart-lab', null])
    }],
    ['[R2-T35] the desktop\'s readers give every answer of the shared rules file', () => {
      for (const group of [RULES.places, RULES.privacy, RULES.alive.cases, RULES.alive.records, RULES.records, RULES.ends]) {
        assert.ok(group.length > 0)
      }
      for (const entry of RULES.places) {
        const root = folder()
        const rule = JSON.parse(JSON.stringify(entry).replaceAll('$T', root).replaceAll('$UID', String(UID))) as typeof entry
        for (const [path, mode] of Object.entries(rule.folders)) privateFolder(path, parseInt(mode, 8))
        const found = resolvePlaces({ env: rule.env, uid: UID, systemRuntimeRoot: join(root, 'system') })
        assert.deepEqual({ data: found.data, state: found.state, runtime: found.runtime, config: found.config }, rule.answer, rule.case)
      }
      for (const rule of RULES.privacy) {
        const root = folder()
        const path = join(root, 'place')
        if (rule.is === 'folder') privateFolder(path)
        if (rule.is === 'file') writeFileSync(path, '')
        if (rule.is === 'link') symlinkSync(privateFolder(join(root, 'real')), path)
        if (rule.mode) chmodSync(path, parseInt(rule.mode, 8))
        assert.equal(privacyFault(path, rule.other_user ? UID + 1 : UID), rule.answer, rule.case)
      }
      const proc = folder()
      mkdirSync(join(proc, 'sys/kernel/random'), { recursive: true })
      writeFileSync(join(proc, 'sys/kernel/random/boot_id'), `${RULES.alive.boot}\n`)
      for (const [pid, line] of Object.entries(RULES.alive.processes)) {
        mkdirSync(join(proc, pid))
        writeFileSync(join(proc, pid, 'stat'), line)
      }
      const madeUp = new Processes(proc)
      for (const rule of RULES.alive.cases) assert.equal(madeUp.isAlive(rule.who), rule.answer, JSON.stringify(rule.who))
      for (const rule of RULES.alive.records) assert.equal(isLive(rule.record, madeUp), rule.answer, rule.case)
      for (const rule of RULES.records) {
        const found = parseRecord(rule.text, SID)
        const known = found && Object.fromEntries(Object.entries(found)
          .filter(([key, value]) => value !== null && key !== 'record_version' && key !== 'future_key'))
        assert.deepEqual(known, rule.answer, rule.case)
      }
      for (const { end, app } of RULES.ends) {
        assert.equal(howItEnded({ at: 0, how: end.how, cause: end.cause, exitCode: end.exit_code, signal: end.signal }), app)
      }
    }],
    ['[R2-T62] the name CFAB makes is the same here and in the runtime', () => {
      assert.ok(RULES.names.length > 0)
      for (const rule of RULES.names) assert.equal(madeNameOf(rule.record), rule.answer)
      assert.equal(makeName({ job: null, agent: 'claude', link: null, folder: '/' }), 'claude: /')
    }],
    ['a record whose unchecked values are of the wrong kind still gives a bot', () => {
      const bot = botOfRecord(aRecord({
        name: 5, folder: null, type: 'x', started_at: 3, registered_at: 'soon', link: { kind: 'epic', epic: 7, store: STORE },
        ended: { at: null, how: 'odd', cause: 4, exit_code: 'x', signal: 2 }, connection: 'held'
      }), CONTEXT)
      assert.deepEqual([bot.name, bot.cwd, bot.job, bot.spawnedAt, bot.place], ['x: 7', '', null, 0, 0])
      assert.deepEqual(bot.ended, { at: 0, how: 'ended', cause: '', exitCode: null, signal: null })
    }]
  ]
}
