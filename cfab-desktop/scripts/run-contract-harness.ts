/**
 * Runnable entry for the CLI contract harness: a drift detector, run by hand or in CI, that exits non-zero
 * when the installed `cfab` binary diverges from the contract the desktop depends on. It prints every
 * check, the test-config, cleanup and executed-hold checks (C10-C13) and the roadmap read checks (C15-C21)
 * included. A CLI without the roadmap verbs reports C15-C21 as [SKIP], which does not fail the run.
 *
 * Usage:
 *
 *   npx tsx scripts/run-contract-harness.ts [--cfab-dir <path>] [--cli <path>]
 *
 * `--cli` runs that executable (a frozen CLI, say) instead of the `cfab` on PATH.
 *
 * Defaults to `fixtures/store`. Its only write there is a reversible archive/unarchive round-trip on
 * `checkout-v2`; every other write goes to a temporary copy. NEVER point this at a real store.
 */

import { resolve } from 'node:path'
import { harnessCheckLines, harnessSummaryLine, runContractHarness } from '../src/main/cli/contractHarness'
import { setCliExecutable } from '../src/main/cli/cliPath'

function parseArgs(argv: string[]): { cfabDir: string; cli: string | null } {
  let cfabDir = 'fixtures/store'
  let cli: string | null = null
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--cfab-dir') {
      cfabDir = argv[++i] ?? cfabDir
    } else if (argv[i] === '--cli') {
      cli = argv[++i] ?? null
    }
  }
  return { cfabDir: resolve(process.cwd(), cfabDir), cli: cli ? resolve(process.cwd(), cli) : null }
}

async function main(): Promise<void> {
  const { cfabDir, cli } = parseArgs(process.argv.slice(2))
  if (cli) {
    setCliExecutable({ executable: cli, bundled: true })
    console.log(`Running the CLI at: ${cli}`)
  }

  console.log(`Running the CLI contract harness against scratch CFAB_DIR: ${cfabDir}`)
  console.log('(never point this at a real store -- its writes are a reversible round-trip and temporary copies)\n')

  const report = await runContractHarness(cfabDir)

  for (const check of report.checks) {
    for (const line of harnessCheckLines(check, Boolean(process.env.HARNESS_VERBOSE))) console.log(line)
  }

  console.log('\nVerb-map capability probe (informational -- "Ships today?" in the RD is authoring-time only; this is the live runtime truth, and is EXPECTED to change as D:1 executes):')
  for (const entry of Object.values(report.capabilities)) {
    console.log(`  ${entry.available ? 'available  ' : 'unavailable'} ${entry.verb} (${entry.hook})`)
  }

  console.log(`\n${harnessSummaryLine(report.checks)}`)

  if (!report.allPassed) {
    console.error('CONTRACT HARNESS FAILED -- the installed cfab binary has diverged from the confirmed contract.')
    process.exitCode = 1
  }
}

main().catch((err: unknown) => {
  console.error('run-contract-harness crashed unexpectedly:', err)
  process.exitCode = 1
})
