// The contract checks of the backlog's reads against the installed `cfab` and the fixture store.

import { spawnCfab } from './spawn'
import { toRoadmapDataResult, type DataResult } from './envelope'
import {
  asBacklogChanges, asBacklogCounts, asBacklogItem, asBacklogList, asBacklogProposal, asBacklogProposals, asBacklogTrail, asPastRuns
} from '../../shared/backlogShapes'
import type { HarnessCheckResult } from './contractHarness'

export const BACKLOG_SKIP_DETAIL = 'this cfab has no backlog counts; run with --cli <a newer cfab>'

const READS: readonly [id: string, words: string[], narrow: (data: unknown) => unknown][] = [
  ['counts', ['counts'], asBacklogCounts],
  ['list', ['list', 'atlas-portal', '--state', 'all', '--with-text'], asBacklogList],
  ['item', ['show', 'atlas-portal-1'], asBacklogItem],
  ['changes', ['changes', 'atlas-portal', 'atlas-portal-1'], asBacklogChanges],
  ['trail-of-run', ['trail', '--run', 'run-0146'], asBacklogTrail],
  ['trail-of-feature', ['trail', '--feature', 'checkout-v2/cart-promotions'], asBacklogTrail],
  ['proposals', ['proposals', 'atlas-portal'], asBacklogProposals],
  ['comparison', ['proposal', 'atlas-portal', 'p-4be19c27'], asBacklogProposal],
  ['first-fill', ['proposal', 'helios-gateway', 'p-91d0a3ce'], asBacklogProposal],
  ['past-runs', ['gather', 'atlas-portal', '--count'], asPastRuns]
]

async function read(cfabDir: string, words: string[]): Promise<DataResult<unknown>> {
  return toRoadmapDataResult(await spawnCfab(['backlog', ...words], { cfabDir }), `backlog ${words[0]}`)
}

/** Each answer has the shape the app reads. All are skipped with a `cfab` from before `backlog counts`. */
export async function runBacklogChecks(cfabDir: string): Promise<HarnessCheckResult[]> {
  const isOlder = (await read(cfabDir, ['counts'])).code === 'UNKNOWN_VERB'
  const checks: HarnessCheckResult[] = []
  for (const [id, words, narrow] of READS) {
    const named = { id: `C22-backlog-${id}`, description: `backlog ${words.join(' ')} answers in the shape the app reads` }
    if (isOlder) {
      checks.push({ ...named, pass: true, skipped: true, detail: BACKLOG_SKIP_DETAIL })
      continue
    }
    const result = await read(cfabDir, words)
    const fits = result.ok && narrow(result.data) !== null
    checks.push({ ...named, pass: fits, detail: result.ok ? (fits ? 'the shape fits' : 'the shape does not fit') : `${result.code}: ${result.message}` })
  }
  return checks
}
