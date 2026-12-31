/**
 * Logic checks for the backlog in the app: its bots, reads, topics, table, comparisons and the first fill. Plain Node:
 * it starts no app and no Electron, and works only in a made-up account of its own. Where the answers of the CLI matter
 * it runs the `cfab` of this repository on a store made for the checks, never the installed one.
 *
 * Usage: npx tsx scripts/run-backlog-harness.ts [part of a check's name]    (exit 0 = every check passed)
 */

import { runHarness } from './checks/runner'
import { guardHarness, makeThrowawayAccount } from './throwawayAccount'
import { backlogBotChecks } from './checks/backlogBots'
import { backlogCallChecks } from './checks/backlogCalls'
import { backlogCompareChecks } from './checks/backlogCompare'
import { backlogPageChecks } from './checks/backlogPage'
import { backlogSeveralChecks } from './checks/backlogSeveral'
import { backlogWholeChecks } from './checks/backlogWhole'

const account = makeThrowawayAccount()
guardHarness(account)

void runHarness('backlog', [...backlogBotChecks(account), ...backlogCallChecks(account), ...backlogPageChecks(), ...backlogSeveralChecks(account), ...backlogCompareChecks(account), ...backlogWholeChecks(account)], async () => account.remove())
