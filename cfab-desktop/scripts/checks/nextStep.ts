import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { getFeature } from '../../src/main/store/loaders/planning'
import type { Feature } from '../../src/shared/types/planning'
import type { ThrowawayAccount } from '../throwawayAccount'
import type { Definition } from './runner'

const SIGNED = '2026-12-20T10:00:00Z'
const OPEN = { signed_at: SIGNED, state: 'open', handled_at: null, by: null, note: null }

async function loaded(account: ThrowawayAccount, runs: unknown[]): Promise<Feature | null> {
  const store = mkdtempSync(join(account.root, 'store-'))
  const folder = join(store, 'planning/epics/store-ops/features/stock-alerts')
  mkdirSync(folder, { recursive: true })
  writeFileSync(join(folder, 'feature.json'), JSON.stringify({ slug: 'stock-alerts', name: 'Stock Alerts', status: 'complete', factory_runs: runs }))
  try {
    return await getFeature(store, 'store-ops', 'stock-alerts')
  } finally {
    rmSync(store, { recursive: true, force: true })
  }
}

export function nextStepChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[R1-T29] the loader keeps the mark of a follow-up as the CLI wrote it', async () => {
      const feature = await loaded(account, [{ run_id: 'r1', plan_slug: '1-x-plan', sign_off: { outcome: 'approved', signed_at: SIGNED }, hand_off: OPEN }])
      assert.deepEqual(feature?.factory_runs[0].hand_off, OPEN)
    }],
    ['[R1-T30] a mark of the wrong shape leaves the run without one, and the feature whole', async () => {
      const feature = await loaded(account, [{ run_id: 'r1', hand_off: 'open' }, { run_id: 'r2', hand_off: { ...OPEN, state: 'odd' } }, { run_id: 'r3', hand_off: OPEN }])
      assert.deepEqual(feature?.factory_runs.map((run) => [run.run_id, run.hand_off?.state]), [['r1', undefined], ['r2', undefined], ['r3', 'open']])
    }]
  ]
}
