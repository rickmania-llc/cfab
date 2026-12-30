import assert from 'node:assert/strict'
import { chmodSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { CliInvoker } from '../../src/main/cli/CliInvoker'
import { runBacklogChecks } from '../../src/main/cli/backlogContract'
import type { DataResult } from '../../src/main/cli/envelope'
import type { SpawnCliOptions, SpawnResult } from '../../src/main/cli/spawn'
import { buildMutateArgv, buildMutateStdin, LONG_RUNNING_VERBS, probeCapabilities, VERB_MAP } from '../../src/main/cli/verbMap'
import { BacklogReader } from '../../src/main/store/backlogReader'
import { toActivityEntry } from '../../src/main/watch/activityClassifier'
import { classifyPath } from '../../src/main/watch/topicMap'
import { reopenNeeded, snapshotTreeIdentity } from '../../src/main/watch/treeIdentity'
import { WatcherService } from '../../src/main/watch/WatcherService'
import { FIRST_VIEW, viewFrom, viewText } from '../../src/shared/backlog/backlogView'
import {
  asBacklogCounts, asBacklogItem, asBacklogList, asBacklogProposal, asBacklogProposals, asBacklogTrail, asPastRuns, hasProblem, type BacklogApi
} from '../../src/shared/backlogShapes'
import type { CliMutateArgsMap, CliMutateVerb } from '../../src/shared/types/cli'
import type { ThrowawayAccount } from '../throwawayAccount'
import { settled } from './doubles'
import { cfab, fixtureStore, withStandIn } from './realCli'
import type { Definition } from './runner'
import { putFile } from './startLab'

const RUN = 'run-0146'
const MARK = 'secret-marker'
const HOLDS_TOPICS = ['backlogs/shop-api/*', 'backlogs/*']

const good = (data: unknown): DataResult<unknown> => ({ ok: true, verb: 'backlog', data })
const refusal = (code: string, message: string, reason?: string): DataResult<unknown> =>
  ({ ok: false, verb: 'backlog', data: null, code, message, details: reason ? { reason } : undefined } as DataResult<unknown>)

const row = (title: string): Record<string, unknown> => ({
  item: 'shop-api-1', project_id: 'shop-api', number: 1, type: 'bug', type_sure: true, impact: 'high', title, description: 'A text', state: 'open',
  place: null, plan: null, reopened: false, feature_missing: false, maybe_same_as: [], merged_into: null, last_check: null, sighting_count: 1,
  run_count: 0, created_at: '2026-01-15T09:00:00Z', updated_at: '2026-01-15T09:00:00Z'
})
const rows = (title = 'Prices'): DataResult<unknown> => good({ items: [row(title)] })
const NUMBERS = {
  project_id: 'shop-api', open: 1, planned: 0, fixed: 0, dismissed: 0, all: 1,
  open_by_impact: { critical: 0, high: 1, medium: 0, low: 0 }, maybe_pairs: 0, proposals: []
}
const NO_TRAIL = { project_ids: [], planned: [], filed: [], seen: [] }

function usualAnswer([command]: string[]): DataResult<unknown> {
  switch (command) {
    case 'list': return rows()
    case 'counts': return good({ projects: [NUMBERS] })
    case 'trail': return good(NO_TRAIL)
    case 'proposals': return good({ project_id: 'shop-api', proposals: [] })
    default: return good({})
  }
}

/** A reader in front of a stand-in for the CLI that notes each call; with *isHeld* the test gives the answers. */
class ReaderLab {
  readonly calls: string[][] = []
  readonly held: ((result: DataResult<unknown>) => void)[] = []
  running = 0
  most = 0
  answer: (words: string[]) => DataResult<unknown> = usualAnswer
  isHeld = false
  readonly reader = new BacklogReader({ getCfabDir: async () => '/made-up/store', source: { readBacklog: (words) => this.call(words) } })

  private async call(words: string[]): Promise<DataResult<unknown>> {
    this.calls.push(words)
    this.running += 1
    this.most = Math.max(this.most, this.running)
    const result = this.isHeld ? await new Promise<DataResult<unknown>>((resolve) => this.held.push(resolve)) : this.answer(words)
    await settled()
    this.running -= 1
    return result
  }

  /** The words of the calls made since the last look. */
  fresh(): string[] {
    return this.calls.splice(0).map((words) => words.join(' '))
  }
}

const LIST = 'list shop-api --state all --with-text'
const EACH_READ: ((reader: BacklogApi) => Promise<unknown>)[] = [
  (reader) => reader.counts(), (reader) => reader.list('shop-api'), (reader) => reader.item('shop-api-1'),
  (reader) => reader.changes('shop-api', ['shop-api-1']), (reader) => reader.trail({ run: RUN }), (reader) => reader.proposals('shop-api'),
  (reader) => reader.proposal('shop-api', 'p-4be19c27'), (reader) => reader.pastRuns('shop-api')
]

const PROPOSAL = { project: 'shop-api', proposal: 'p-4be19c27' }
const EXAMPLES: { [Verb in Extract<CliMutateVerb, `backlog${string}`>]: [CliMutateArgsMap[Verb], string[]] } = {
  backlogAdd: [{ project: 'shop-api', item: { title: 'Prices', type: 'bug', impact: 'high' }, asNew: true }, ['add', '--items-file', '-', '--as-new', '--', 'shop-api']],
  backlogChange: [
    { item: 'shop-api-7', impact: 'low', type: 'fix', notSameAs: ['shop-api-2'] },
    ['change', '--type', 'fix', '--impact', 'low', '--not-same-as', 'shop-api-2', '--', 'shop-api-7']
  ],
  backlogDismiss: [{ items: ['shop-api-1', 'shop-api-2'], reason: 'Meant' }, ['dismiss', '--reason-file', '-', '--', 'shop-api-1', 'shop-api-2']],
  backlogClose: [{ items: ['shop-api-1'], commit: 'a81c0de9', note: 'Done' }, ['close', '--commit', 'a81c0de9', '--note-file', '-', '--', 'shop-api-1']],
  backlogReopen: [{ items: ['shop-api-1'], note: 'Again' }, ['reopen', '--note-file', '-', '--', 'shop-api-1']],
  backlogMerge: [{ item: 'shop-api-7', into: 'shop-api-2' }, ['merge', '--into', 'shop-api-2', '--', 'shop-api-7']],
  backlogUnmerge: [{ item: 'shop-api-7' }, ['unmerge', '--', 'shop-api-7']],
  backlogMarkdown: [
    { project: 'shop-api', items: ['shop-api-1', 'shop-api-2'], out: '/made-up/list.md', withVulnerabilities: true },
    ['markdown', '--out', '/made-up/list.md', '--force', '--items', 'shop-api-1,shop-api-2', '--with-vulnerabilities', '--', 'shop-api']
  ],
  backlogCompare: [
    { project: 'shop-api', from: 'Lee', name: 'list.md', list: { text: '- Prices' } },
    ['compare', '--by', 'desktop', '--from', 'Lee', '--name', 'list.md', '--list-file', '-', '--', 'shop-api']
  ],
  backlogGather: [{ project: 'shop-api', replace: true }, ['gather', '--propose', '--by', 'desktop', '--replace', '--', 'shop-api']],
  backlogDecide: [
    { ...PROPOSAL, revision: 7, decisions: [{ entry: 2, do: 'leave_out' }] }, ['decide', '--input', '-', '--revision', '7', '--', 'shop-api', 'p-4be19c27']
  ],
  backlogAccept: [
    { ...PROPOSAL, revision: 7, entries: [1, 3], preview: true }, ['accept', '--revision', '7', '--entries', '1,3', '--preview', '--', 'shop-api', 'p-4be19c27']
  ],
  backlogDiscard: [PROPOSAL, ['discard', '--', 'shop-api', 'p-4be19c27']],
  backlogAnswer: [{ ...PROPOSAL, out: '/made-up/answer.md' }, ['answer', '--out', '/made-up/answer.md', '--force', '--', 'shop-api', 'p-4be19c27']]
}

/** An invoker that starts nothing and notes what it would start. */
export function invokerLab(answer: Partial<SpawnResult> = {}): { invoker: CliInvoker; started: { argv: string[]; options?: SpawnCliOptions }[] } {
  const started: { argv: string[]; options?: SpawnCliOptions }[] = []
  const invoker = new CliInvoker({
    getCfabDir: async () => '/made-up/store',
    spawn: async (argv, options) => {
      started.push({ argv, options })
      return { stdout: '', stderr: '', exitCode: 0, ...answer }
    }
  })
  return { invoker, started }
}

/** An older `cfab`: its group `backlog` has no `counts`. */
const OLDER = `
if [ "$1 $2" = "backlog counts" ]; then
  echo '{"ok": false, "verb": "backlog counts", "error": {"code": "UNKNOWN_VERB", "message": "Unknown verb"}}'
  exit 3
fi
echo help`

const pause = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms))

/** Waits for *topic* for as long as a slow computer may need. */
async function arrived(topics: string[], topic: string): Promise<void> {
  for (let turn = 0; turn < 100 && !topics.includes(topic); turn += 1) await pause(50)
  assert.ok(topics.includes(topic), `only ${JSON.stringify(topics)} came`)
}

async function withWatch(store: string, act: (topics: string[], service: WatcherService) => Promise<void>): Promise<void> {
  const topics: string[] = []
  mkdirSync(join(store, 'planning'), { recursive: true })
  const service = new WatcherService({
    getCfabDir: async () => store, getProjectRoots: async () => [], coalescerOptions: { debounceMs: 20 }, onCoalescedEvent: (event) => topics.push(event.topic)
  })
  // There is no window here that could be told.
  Object.assign((service as unknown as { subscriptions: object }).subscriptions, { broadcastToAll: () => {} })
  await service.start()
  await pause(200)
  try {
    await act(topics, service)
  } finally {
    await service.stop()
  }
}

function readerChecks(): Definition[] {
  return [
    ['[R12-T1] the same question at the same time is one call', async () => {
      const lab = new ReaderLab()
      lab.isHeld = true
      const asked = Promise.all([1, 2, 3].map(() => lab.reader.list('shop-api')))
      await settled()
      assert.deepEqual(lab.fresh(), [LIST])
      lab.held[0](rows())
      const [first, ...others] = await asked
      assert.equal(first.state, 'ok')
      for (const other of others) assert.deepEqual(other, first)
    }],
    ['[R12-T2] an answer is kept until a topic drops it', async () => {
      const lab = new ReaderLab()
      await lab.reader.list('shop-api')
      assert.equal(lab.fresh().length, 1)
      assert.equal((await lab.reader.list('shop-api')).state, 'ok')
      assert.deepEqual(lab.fresh(), [])
    }],
    ['[R12-T3] at most four processes run at once', async () => {
      const lab = new ReaderLab()
      const answers = await Promise.all(Array.from({ length: 10 }, (_, index) => lab.reader.list(`shop-${index}`)))
      assert.equal(lab.most, 4)
      assert.deepEqual(answers.map(({ state }) => state), Array(10).fill('ok'))
    }],
    ['[R12-T4] a late answer never replaces a newer one', async () => {
      const lab = new ReaderLab()
      lab.isHeld = true
      const old = lab.reader.list('shop-api')
      await settled()
      lab.reader.dropForTopic('backlogs/shop-api/*')
      const newer = lab.reader.list('shop-api')
      await settled()
      lab.held[1](rows('New state'))
      await newer
      lab.held[0](rows('Old state'))
      await old
      const kept = await lab.reader.list('shop-api')
      assert.equal(kept.state === 'ok' && kept.data[0].title, 'New state')
      assert.equal(lab.calls.length, 2)
    }],
    ['[R12-T5] a topic of a project drops only what depends on it', async () => {
      const lab = new ReaderLab()
      const ask = async (): Promise<void> => {
        await Promise.all([lab.reader.list('shop-api'), lab.reader.list('cart-web'), lab.reader.counts(), lab.reader.trail({ run: RUN })])
      }
      await ask()
      lab.fresh()
      lab.reader.dropForTopic('backlogs/shop-api/*')
      await ask()
      assert.deepEqual(lab.fresh().sort(), ['counts', LIST, `trail --run ${RUN}`])
    }],
    ['[R12-T6] a change in planning drops trails and lists', async () => {
      const lab = new ReaderLab()
      const ask = async (): Promise<void> => {
        await Promise.all([lab.reader.list('shop-api'), lab.reader.trail({ run: RUN }), lab.reader.proposals('shop-api')])
      }
      await ask()
      lab.fresh()
      lab.reader.dropForTopic('planning/*')
      await ask()
      const again = lab.fresh()
      assert.ok(again.includes(LIST) && again.includes(`trail --run ${RUN}`), JSON.stringify(again))
    }],
    ['[R12-T7] a switch of the store branch drops everything', async () => {
      const lab = new ReaderLab()
      const ask = async (): Promise<void> => {
        await Promise.all(['shop-api', 'cart-web', 'mail-jobs'].map((project) => lab.reader.list(project)))
      }
      await ask()
      assert.equal(lab.fresh().length, 3)
      lab.reader.dropAll()
      await ask()
      assert.equal(lab.fresh().length, 3)
    }],
    ['[R12-T8] each failure has its own state', async () => {
      const results = [
        refusal('UNKNOWN_VERB', 'Unknown verb'), refusal('PRECONDITION_ERROR', "Unknown project 'shop-api'", 'unknown_project'),
        good({ counts: {} }), refusal('IO_ERROR', 'The disk is full')
      ]
      const reads = await Promise.all(results.map((result) => {
        const lab = new ReaderLab()
        lab.answer = () => result
        return lab.reader.list('shop-api')
      }))
      assert.deepEqual(reads.map(({ state }) => state), ['unavailable', 'not_found', 'invalid', 'error'])
      assert.deepEqual(reads[3], { state: 'error', message: 'The disk is full' })
    }],
    ['[R12-T9] a failure is not kept as an answer after a topic', async () => {
      const lab = new ReaderLab()
      lab.answer = () => refusal('IO_ERROR', 'The disk is full')
      assert.equal((await lab.reader.list('shop-api')).state, 'error')
      lab.answer = usualAnswer
      lab.reader.dropForTopic('backlogs/shop-api/*')
      assert.equal((await lab.reader.list('shop-api')).state, 'ok')
    }],
    ['[R12-T10] a bad name never reaches the CLI', async () => {
      const lab = new ReaderLab()
      const reads = [await lab.reader.list('--all-projects'), await lab.reader.item('x'), await lab.reader.proposal('shop-api', '../p')]
      assert.deepEqual(reads.map(({ state }) => state), ['not_found', 'not_found', 'not_found'])
      assert.deepEqual(lab.calls, [])
    }],
    ['[R12-T11] no read of the app can write or note a session', async () => {
      const lab = new ReaderLab()
      for (const read of EACH_READ) await read(lab.reader)
      assert.deepEqual(lab.calls.map(([command]) => command), ['counts', 'list', 'show', 'changes', 'trail', 'proposals', 'proposal', 'gather'])
      for (const words of lab.calls) assert.ok(!words.some((word) => ['--for-bot', '--propose', '--replace', '--out'].includes(word)), words.join(' '))
      assert.deepEqual(lab.calls[7], ['gather', 'shop-api', '--count'])
    }],
    ['[R12-T12] list asks for all states once', async () => {
      const lab = new ReaderLab()
      await lab.reader.list('shop-api')
      assert.equal(lab.calls.length, 1)
      // The search looks into the texts, so the one call brings them too.
      assert.deepEqual(lab.calls[0], ['list', 'shop-api', '--state', 'all', '--with-text'])
    }]
  ]
}

function shapeChecks(account: ThrowawayAccount): Definition[] {
  const answerOf = (...words: string[]): unknown => {
    const { code, answer } = cfab(account, fixtureStore(account), ['backlog', ...words])
    assert.equal(code, 0, JSON.stringify(answer))
    return answer.data
  }
  return [
    ['[R12-T13] the shapes take the answers of the CLI', () => {
      assert.ok((asBacklogCounts(answerOf('counts')) ?? []).some((counts) => !hasProblem(counts) && counts.project_id === 'atlas-portal' && counts.open === 3))
      assert.equal(asBacklogList(answerOf('list', 'atlas-portal', '--state', 'all', '--with-text'))?.length, 7)
      assert.equal(asBacklogItem(answerOf('show', 'atlas-portal-1'))?.sightings.length, 4)
      assert.equal(asBacklogTrail(answerOf('trail', '--run', RUN))?.filed.length, 1)
      assert.equal(asBacklogProposals(answerOf('proposals', 'atlas-portal'))?.length, 1)
      for (const [project, id] of [['atlas-portal', 'p-4be19c27'], ['helios-gateway', 'p-91d0a3ce']]) assert.equal(asBacklogProposal(answerOf('proposal', project, id))?.id, id)
      assert.ok(asPastRuns(answerOf('gather', 'atlas-portal', '--count')))
    }],
    ['[R12-T14] unknown keys are ignored', () => {
      assert.deepEqual(asBacklogCounts({ projects: [{ ...NUMBERS, later: 4 }], more: true }), [NUMBERS])
    }],
    ['[R12-T15] a missing key makes an answer invalid', () => {
      const without = (data: object, key: string): unknown => Object.fromEntries(Object.entries(data).filter(([each]) => each !== key))
      assert.equal(asBacklogCounts({ projects: [without(NUMBERS, 'open')] }), null)
      assert.equal(asBacklogProposal(without(answerOf('proposal', 'atlas-portal', 'p-4be19c27') as object, 'rows')), null)
    }],
    ['[R12-T16] a project with a problem is a valid count', () => {
      const read = asBacklogCounts({ projects: [NUMBERS, { project_id: 'mail-jobs', problem: 'It cannot be read' }] })
      assert.deepEqual(read, [NUMBERS, { project_id: 'mail-jobs', problem: 'It cannot be read' }])
    }],
    ['[R12-T33] the fixture store with backlogs is clean', () => {
      const { code, answer } = cfab(account, fixtureStore(account), ['validate'])
      assert.deepEqual([code, answer.result], [0, { clean: true, issues: [] }])
    }]
  ]
}

function watchChecks(account: ThrowawayAccount): Definition[] {
  const store = (name: string): string => join(account.root, name)
  return [
    ['[R12-T17] a change of an item gives two topics', () => {
      assert.deepEqual(classifyPath('backlogs/shop-api/items/7.json')?.topics, HOLDS_TOPICS)
    }],
    ["[R12-T18] a change of a proposal or the backlog's own file gives the same topics", () => {
      for (const path of ['backlog.json', 'proposals/p-4be19c27.json']) assert.deepEqual(classifyPath(`backlogs/shop-api/${path}`)?.topics, HOLDS_TOPICS)
    }],
    ['[R12-T19] lock and temporary files give no topic', () => {
      for (const path of ['backlog.json.lock', 'items/7.json.k2x8s1ab.tmp', '.backlog.json.k2x8s1ab.tmp', 'items/7.json.k2x8s1ab.bak']) {
        assert.equal(classifyPath(`backlogs/shop-api/${path}`), null, path)
      }
    }],
    ['[R12-T20] the first item of a store arrives', async () => {
      await withWatch(store('watched-new'), async (topics) => {
        putFile(join(store('watched-new'), 'backlogs/shop-api/items/1.json'), '{}')
        await arrived(topics, 'backlogs/shop-api/*')
      })
    }],
    ['[R12-T21] a backlogs folder that is replaced is watched again', async () => {
      const root = store('watched-again')
      const item = join(root, 'backlogs/shop-api/items/1.json')
      putFile(item, '{}')
      await withWatch(root, async (topics, service) => {
        const before = await snapshotTreeIdentity(root)
        rmSync(join(root, 'backlogs'), { recursive: true })
        // Another folder in between, or the new one may get the number of the old one.
        mkdirSync(join(root, 'planning/between'))
        mkdirSync(join(root, 'backlogs'))
        assert.equal(reopenNeeded(before, await snapshotTreeIdentity(root)), true)
        service.refresh()
        await pause(300)
        topics.length = 0
        putFile(item, '{"new": true}')
        await arrived(topics, 'backlogs/shop-api/*')
      })
    }],
    ['[R12-T22] the activity feed says which backlog changed', () => {
      const event = classifyPath('backlogs/shop-api/items/7.json')
      assert.ok(event)
      const entry = toActivityEntry({ topic: event.topics[0], entityRef: event.entityRef, count: 1, reread: false })
      assert.equal(entry.classification, 'backlog of shop-api changed')
    }]
  ]
}

function writeChecks(account: ThrowawayAccount): Definition[] {
  const compare = (from: string, list = '- Prices'): CliMutateArgsMap['backlogCompare'] => ({ project: 'shop-api', from, list: { text: list } })
  return [
    ['[R12-T23] each write has the arguments of its command', () => {
      const verbs = Object.keys(EXAMPLES) as (keyof typeof EXAMPLES)[]
      assert.equal(verbs.length, 14)
      for (const verb of verbs) {
        const [args, words] = EXAMPLES[verb]
        assert.deepEqual(buildMutateArgv(verb, args), ['backlog', ...words])
        assert.deepEqual(VERB_MAP.find((entry) => entry.verb === verb)?.argvBase, ['backlog', words[0]])
      }
    }],
    ['[R12-T24] texts go to the standard input only', () => {
      const calls: { [Verb in CliMutateVerb]?: CliMutateArgsMap[Verb] } = {
        backlogAdd: { project: 'shop-api', item: { title: MARK, type: 'bug', impact: 'high', description: MARK } },
        backlogChange: { item: 'shop-api-1', description: MARK },
        backlogDismiss: { items: ['shop-api-1'], reason: MARK },
        backlogClose: { items: ['shop-api-1'], note: MARK },
        backlogReopen: { items: ['shop-api-1'], note: MARK },
        backlogCompare: compare('Lee', `- ${MARK}`)
      }
      for (const [verb, args] of Object.entries(calls) as [CliMutateVerb, never][]) {
        assert.ok(!buildMutateArgv(verb, args).join(' ').includes(MARK), verb)
        assert.ok(String(buildMutateStdin(verb, args)).includes(MARK), verb)
      }
    }],
    ['a changed title is never an argument', () => {
      const args = { item: 'shop-api-1', impact: 'low', title: MARK } as CliMutateArgsMap['backlogChange']
      assert.ok(!buildMutateArgv('backlogChange', args).join(' ').includes(MARK))
    }],
    ['[R12-T25] a comparison of the app says that it is one', () => {
      const argv = buildMutateArgv('backlogCompare', compare('Lee')).join(' ')
      for (const part of ['--by desktop', '--from Lee', '--list-file -']) assert.ok(argv.includes(part), part)
    }],
    ['[R12-T26] a sender that looks like an option is a value', () => {
      const args = { ...compare('--as-free'), project: 'atlas-portal' }
      const store = fixtureStore(account)
      const { code, answer } = cfab(account, store, buildMutateArgv('backlogCompare', args), buildMutateStdin('backlogCompare', args))
      assert.equal(code, 0, JSON.stringify(answer))
      const senders = (cfab(account, store, ['backlog', 'proposals', 'atlas-portal']).answer.data as { proposals: { sender: string }[] }).proposals.map(({ sender }) => sender)
      assert.ok(senders.includes('--as-free'), JSON.stringify(senders))
    }],
    ['[R12-T27] long writes have more time', () => {
      for (const verb of ['backlogGather', 'backlogAccept'] as const) assert.ok(LONG_RUNNING_VERBS.has(verb), verb)
    }],
    ['[R12-T28] a call of the app carries no session ID', async () => {
      process.env.CFAB_SESSION_ID = 'made-up-session'
      try {
        await withStandIn(account, 'env >> "$here/environment"\necho "{}"', async (noted) => {
          const invoker = new CliInvoker({ getCfabDir: async () => join(account.root, 'nowhere') })
          await invoker.readBacklog(['counts'])
          await invoker.mutate('backlogUnmerge', { item: 'shop-api-1' })
          const environment = noted('environment')
          assert.equal(environment.match(/^CFAB_DIR=/gm)?.length, 2)
          assert.ok(!environment.includes('CFAB_SESSION_ID'), environment)
        })
      } finally {
        delete process.env.CFAB_SESSION_ID
      }
    }],
    ['[R12-T29] a chosen file is measured before it is read', async () => {
      const path = join(account.root, 'large.md')
      writeFileSync(path, Buffer.alloc(2 * 1024 * 1024, 'a'))
      // Nobody may read it, so an attempt would give another reason.
      chmodSync(path, 0o000)
      const { invoker, started } = invokerLab()
      const result = await invoker.mutate('backlogCompare', { project: 'shop-api', from: 'Lee', list: { path } })
      assert.deepEqual([result.ok, result.details?.reason, started.length], [false, 'too_large', 0])
    }],
    ['[R12-T30] the bytes of a file reach the CLI as they are', async () => {
      const path = join(account.root, 'latin.md')
      const bytes = Buffer.from([0x2d, 0x20, 0x53, 0x74, 0x72, 0x61, 0xdf, 0x65, 0x0a])
      writeFileSync(path, bytes)
      const list = { project: 'atlas-portal', from: 'Lee', list: { path } }
      await withStandIn(account, 'cat > "$here/input"', async (noted) => {
        await new CliInvoker({ getCfabDir: async () => join(account.root, 'nowhere') }).mutate('backlogCompare', list)
        assert.deepEqual(Buffer.from(noted('input'), 'latin1'), bytes)
      })
      const store = fixtureStore(account)
      const real = new CliInvoker({
        getCfabDir: async () => store,
        spawn: async (argv, options) => {
          const { code, answer } = cfab(account, store, argv, options?.stdin)
          return { stdout: JSON.stringify(answer), stderr: '', exitCode: code ?? -1 }
        }
      })
      const result = await real.mutate('backlogCompare', list)
      assert.deepEqual([result.ok, result.details?.reason, result.message], [false, 'not_utf8', 'The list is not UTF-8 text (byte 6)'])
    }]
  ]
}

function olderChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R12-T31] an older cfab is known as one', async () => {
      const able = async (script: string): Promise<[string, boolean][]> => withStandIn(account, script, async () =>
        Object.values(await probeCapabilities(join(account.root, 'nowhere'))).map(({ verb, available }) => [verb, available]))
      const older = await able(OLDER)
      const newer = await able('echo help')
      const isBacklog = ([verb]: [string, boolean]): boolean => verb.startsWith('backlog')
      assert.ok(older.filter(isBacklog).length === 15 && older.filter(isBacklog).every(([, available]) => !available), JSON.stringify(older))
      assert.deepEqual(older.filter((each) => !isBacklog(each)), newer.filter((each) => !isBacklog(each)))
    }],
    ['[R12-T32] the contract checks are skipped with an older cfab', async () => {
      const checks = await withStandIn(account, OLDER, () => runBacklogChecks(fixtureStore(account)))
      assert.ok(checks.length > 0)
      assert.deepEqual(checks.map(({ pass, skipped }) => [pass, skipped]), checks.map(() => [true, true]))
    }],
    ['[R12-T34] the app stores no backlog data of its own', () => {
      const shown = { ...FIRST_VIEW, title: 'Prices', items: [row('Prices')] }
      const view = {
        ...shown, filter: { state: 'fixed' as const, type: 'bug' as const, impact: 'high' as const, words: 'Prices' },
        sort: { column: 'age' as const, isDown: true, number: 12 }, widths: { panel: 480, state: 'open' }
      }
      const text = viewText(view)
      assert.deepEqual(JSON.parse(text), { filter: { state: 'fixed', type: 'bug', impact: 'high' }, sort: { column: 'age', isDown: true }, widths: { panel: 480 } })
      assert.deepEqual(viewFrom(text), JSON.parse(text))
    }]
  ]
}

export function backlogCallChecks(account: ThrowawayAccount): Definition[] {
  return [...readerChecks(), ...shapeChecks(account), ...watchChecks(account), ...writeChecks(account), ...olderChecks(account)]
}
