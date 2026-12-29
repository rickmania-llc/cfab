/**
 * Logic checks for the bots on the screens: status, faces, words, search, groups, notifications, quitting, the
 * palette and Settings. Plain Node with stand-ins: it starts no process and works only in a made-up account of its own.
 *
 * Usage: npx tsx scripts/run-bots-harness.ts [part of a check's name]    (exit 0 = every check passed)
 */

import { runHarness } from './checks/runner'
import { guardHarness, makeThrowawayAccount } from './throwawayAccount'
import { alertChecks } from './checks/alerts'
import { statusChecks } from './checks/status'
import { wordChecks } from './checks/words'
import { faceChecks } from './checks/faces'
import { wallChecks } from './checks/wall'
import { workChecks } from './checks/work'
import { cardChecks } from './checks/cards'
import { crewPageChecks } from './checks/crewPage'
import { openBotChecks } from './checks/openBot'
import { notificationChecks } from './checks/notifications'
import { quittingChecks } from './checks/quitting'
import { systemNoticeChecks } from './checks/systemNotices'
import { typingChecks } from './checks/typing'
import { terminalKeyChecks } from './checks/terminalKeys'
import { settingsChecks } from './checks/settings'
import { paletteChecks } from './checks/palette'
import { restOfCrewChecks } from './checks/restOfCrew'
import { floorChecks } from './checks/floor'
import { deskChecks } from './checks/desk'
import { onTheWorkChecks } from './checks/onTheWork'
import { sendBotChecks } from './checks/sendBot'
import { branchSwitchChecks } from './checks/branchSwitch'
import { nextStepChecks } from './checks/nextStep'

const account = makeThrowawayAccount()
guardHarness(account)

void runHarness('bots', [...statusChecks(), ...wordChecks(), ...faceChecks(), ...crewPageChecks(), ...cardChecks(), ...openBotChecks(), ...wallChecks(), ...workChecks(), ...onTheWorkChecks(), ...restOfCrewChecks(account), ...deskChecks(account), ...floorChecks(account), ...notificationChecks(account), ...alertChecks(account), ...typingChecks(), ...terminalKeyChecks(), ...systemNoticeChecks(), ...quittingChecks(account), ...settingsChecks(), ...paletteChecks(), ...nextStepChecks(account), ...sendBotChecks(account), ...branchSwitchChecks(account)], async () => account.remove())
