import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, renameSync, symlinkSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { setTimeout as after } from 'node:timers/promises'
import { BranchWatcher } from '../../src/main/watch/branchWatcher'
import type { ThrowawayAccount } from '../throwawayAccount'
import type { Definition } from './runner'

const LONGEST_MS = 5000

/** A store with two branches behind a symlink, as the CLI lays it out. */
class TwoBranches {
  readonly store: string
  readonly reloads: boolean[] = []
  readonly watcher: BranchWatcher
  private readonly root: string

  constructor(account: ThrowawayAccount) {
    this.root = mkdtempSync(join(account.root, 'branches-'))
    this.store = join(this.root, 'store')
    for (const branch of ['main', 'other']) mkdirSync(join(this.root, branch))
    this.writeManifest('main', 'main', 1)
    this.writeManifest('other', 'main', 1)
    this.pointTo('main')
    this.watcher = new BranchWatcher({
      getCfabDir: async () => this.store,
      onReload: ({ branchChanged }) => this.reloads.push(branchChanged),
      onSuppressStart: () => {}, onSuppressEnd: () => {}, onManifestAbsent: () => {}, onManifestPresent: () => {}
    })
  }

  writeManifest(dir: string, active_branch: string, generation: number): void {
    const path = join(this.root, dir, 'manifest.json')
    writeFileSync(`${path}.new`, JSON.stringify({ store_schema_version: 1, active_branch, generation }))
    renameSync(`${path}.new`, path)
  }

  pointTo(branch: string): void {
    symlinkSync(join(this.root, branch), `${this.store}.new`)
    renameSync(`${this.store}.new`, this.store)
  }

  async reloaded(count: number): Promise<boolean[]> {
    for (const end = Date.now() + LONGEST_MS; this.reloads.length < count && Date.now() < end;) await after(50)
    return this.reloads
  }
}

export function branchSwitchChecks(account: ThrowawayAccount): Definition[] {
  return [
    ['[M-17] a switch made in a terminal is noticed, there and back', async () => {
      const branches = new TwoBranches(account)
      await branches.watcher.start()
      try {
        branches.pointTo('other')
        branches.writeManifest('other', 'other', 2)
        assert.deepEqual(await branches.reloaded(1), [true])
        branches.pointTo('main')
        branches.writeManifest('main', 'main', 3)
        assert.deepEqual(await branches.reloaded(2), [true, true])
      } finally {
        await branches.watcher.stop()
      }
    }],
    ['[M-17] a manifest that is written long after the swap is noticed too', async () => {
      const branches = new TwoBranches(account)
      await branches.watcher.start()
      try {
        branches.pointTo('other')
        await after(1500)
        assert.deepEqual(branches.reloads, [])
        branches.writeManifest('other', 'other', 2)
        assert.deepEqual(await branches.reloaded(1), [true])
      } finally {
        await branches.watcher.stop()
      }
    }],
    ['[M-17] a switch that is reported by the app reloads once', async () => {
      const branches = new TwoBranches(account)
      await branches.watcher.start()
      try {
        branches.pointTo('other')
        branches.writeManifest('other', 'other', 2)
        await branches.watcher.recheck()
        await after(1500)
        assert.deepEqual(branches.reloads, [true])
      } finally {
        await branches.watcher.stop()
      }
    }]
  ]
}
