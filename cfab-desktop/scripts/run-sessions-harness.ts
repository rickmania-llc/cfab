/**
 * Logic checks for held sessions: places, records, the protocol, views, starting, ending and reopening. Plain Node
 * with stand-ins: it starts no process, signals none, and works only in a made-up account of its own.
 *
 * Usage: npx tsx scripts/run-sessions-harness.ts [part of a check's name]    (exit 0 = every check passed)
 */

import { runHarness } from './checks/runner'
import { guardHarness, makeThrowawayAccount } from './throwawayAccount'
import { fenceChecks } from './checks/fences'
import { readerChecks } from './checks/readers'

const account = makeThrowawayAccount()
guardHarness(account)

void runHarness('sessions', [...fenceChecks(), ...readerChecks(account)], async () => account.remove())
