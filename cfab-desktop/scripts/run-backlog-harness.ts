/**
 * Logic checks for the backlog in the app: its bots, reads, topics, table, comparisons and the first fill. Plain Node
 * with stand-ins: it starts no app, no Electron and no real `cfab`, and works only in a made-up account of its own.
 *
 * Usage: npx tsx scripts/run-backlog-harness.ts [part of a check's name]    (exit 0 = every check passed)
 */

import { runHarness } from './checks/runner'
import { guardHarness, makeThrowawayAccount } from './throwawayAccount'
import { backlogBotChecks } from './checks/backlogBots'

const account = makeThrowawayAccount()
guardHarness(account)

void runHarness('backlog', [...backlogBotChecks(account)], async () => account.remove())
