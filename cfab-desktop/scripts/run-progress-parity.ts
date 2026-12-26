/**
 * Parity harness for the desktop progress.md parser. Reads the same fixture
 * set the factory_bookkeeping pytest suite reads, so the Python and desktop
 * parsers are pinned to one expected.json and cannot drift apart.
 *
 * Usage (from cfab-desktop/):
 *
 *   npx tsx scripts/run-progress-parity.ts
 *
 * Exits non-zero when either fixture parses to anything but expected.json.
 */

import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { parseProgressMd } from '../src/main/store/loaders/progressMdParser'

const FIXTURE_DIR = resolve(process.cwd(), '../cfab/deploy/cfab/templates/factory/tests/fixtures/progress-parity')
const FIXTURES = ['without-bullets.md', 'with-bullets.md']

async function main(): Promise<void> {
  const expected: unknown = JSON.parse(await readFile(resolve(FIXTURE_DIR, 'expected.json'), 'utf8'))
  let passed = 0
  for (const name of FIXTURES) {
    const text = await readFile(resolve(FIXTURE_DIR, name), 'utf8')
    try {
      assert.deepStrictEqual(parseProgressMd(text), expected)
      passed += 1
      console.log(`[PASS] ${name} parses to expected.json`)
    } catch (error) {
      console.log(`[FAIL] ${name} parses to expected.json`)
      console.log(`       ${error instanceof Error ? error.message : String(error)}`)
    }
  }
  console.log(JSON.stringify({ harness: 'progress-parity', passed, total: FIXTURES.length }))
  if (passed !== FIXTURES.length) process.exitCode = 1
}

main().catch((error: unknown) => {
  console.error('progress-parity harness crashed:', error instanceof Error ? error.message : String(error))
  process.exitCode = 1
})
