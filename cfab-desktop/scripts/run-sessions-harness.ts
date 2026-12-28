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
import { directoryChecks } from './checks/directory'
import { environmentChecks } from './checks/environment'
import { viewChecks } from './checks/views'
import { watchingChecks } from './checks/watching'
import { versionChecks } from './checks/versions'
import { startingChecks } from './checks/starting'
import { fallbackChecks } from './checks/fallback'
import { endingChecks } from './checks/ending'
import { closingChecks } from './checks/closing'
import { seeingChecks } from './checks/seeing'
import { crewRunChecks } from './checks/crewRuns'
import { notConnectedChecks } from './checks/notConnected'
import { stoppedChecks } from './checks/stopped'
import { namingChecks } from './checks/naming'
import { stripChecks } from './checks/strip'
import { notificationChecks } from './checks/notifications'
import { quittingChecks } from './checks/quitting'
import { settingsChecks } from './checks/settings'
import { afterRestartChecks } from './checks/afterRestart'

const account = makeThrowawayAccount()
guardHarness(account)

void runHarness('sessions', [...fenceChecks(), ...readerChecks(account), ...directoryChecks(account), ...environmentChecks(), ...viewChecks(account), ...watchingChecks(account), ...versionChecks(account), ...startingChecks(account), ...fallbackChecks(account), ...endingChecks(account), ...closingChecks(account), ...seeingChecks(account), ...crewRunChecks(account), ...notConnectedChecks(account), ...stoppedChecks(account), ...namingChecks(account), ...stripChecks(account), ...notificationChecks(account), ...quittingChecks(account), ...settingsChecks(), ...afterRestartChecks(account)], async () => account.remove())
