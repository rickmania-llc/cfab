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
import { earlierChecks } from './checks/earlier'
import { handOverChecks } from './checks/handOver'
import { directoryChecks } from './checks/directory'
import { environmentChecks } from './checks/environment'
import { viewChecks } from './checks/views'
import { resizingChecks } from './checks/resizing'
import { watchingChecks } from './checks/watching'
import { coveredPageChecks } from './checks/openBot'
import { versionChecks } from './checks/versions'
import { startingChecks } from './checks/starting'
import { fallbackChecks } from './checks/fallback'
import { endingChecks } from './checks/ending'
import { closingChecks } from './checks/closing'
import { seeingChecks } from './checks/seeing'
import { requestChecks } from './checks/requests'
import { crewRunChecks } from './checks/crewRuns'
import { notConnectedChecks } from './checks/notConnected'
import { stoppedChecks } from './checks/stopped'
import { namingChecks } from './checks/naming'
import { stripChecks } from './checks/strip'
import { capabilityChecks } from './checks/capabilities'
import { afterRestartChecks } from './checks/afterRestart'

const account = makeThrowawayAccount()
guardHarness(account)

void runHarness('sessions', [...fenceChecks(), ...readerChecks(account), ...directoryChecks(account), ...earlierChecks(account), ...handOverChecks(account), ...environmentChecks(), ...viewChecks(account), ...resizingChecks(), ...watchingChecks(account), ...coveredPageChecks(account), ...versionChecks(account), ...startingChecks(account), ...fallbackChecks(account), ...endingChecks(account), ...closingChecks(account), ...seeingChecks(account), ...requestChecks(account), ...crewRunChecks(account), ...notConnectedChecks(account), ...stoppedChecks(account), ...namingChecks(account), ...stripChecks(account), ...afterRestartChecks(account), ...capabilityChecks(account)], async () => account.remove())
