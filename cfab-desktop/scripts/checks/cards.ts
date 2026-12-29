import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import {
  answerOf, answered, canBePressed, choose, emptyForm, isAnsweredByClick, isFree, sending, standing, writeOwn
} from '../../src/shared/bots/answerForm'
import { cardOf, type BotCard } from '../../src/shared/bots/botCard'
import { CARD_BUTTONS, CARD_HEADLINES, NO_WORK_YET, notSentText, REQUEST_BUTTONS } from '../../src/shared/bots/botText'
import { botMenu } from '../../src/shared/bots/crew'
import { editOf, visibleText } from '../../src/shared/bots/shownText'
import { stoppedTogether } from '../../src/shared/bots/stoppedTogether'
import type { BotNeed, BotQuestion, BotRequest, SessionInfo } from '../../src/shared/ipc'
import { REPLIES } from '../../src/shared/runStatus'
import { aBot, aBotsRun, DESKTOP_ROOT, T0 } from './fixtures'
import type { Definition } from './runner'

const COLOUR: BotQuestion = { header: 'Colour', text: 'Which colour?', several: false, choices: [{ label: 'Red', about: '' }, { label: 'Green', about: '' }] }
const SIZES: BotQuestion = { ...COLOUR, header: 'Sizes', text: 'Which sizes?', several: true }

const permission = (over: Partial<BotRequest> = {}): BotRequest => ({
  id: 'p-1', kind: 'permission', text: 'npm test', about: 'command', questions: [], ofHelper: false, since: T0, canAnswer: true, why: null, ...over
})
const question = (over: Partial<BotRequest> = {}): BotRequest => permission({ id: 'q-1', kind: 'question', about: null, text: COLOUR.text, questions: [COLOUR], ...over })

const waiting = (need: BotNeed, over: Partial<SessionInfo> = {}): SessionInfo =>
  aBot({ job: 'factory', client: 'claude', hold: 'helper', look: 'waiting', state: 'waiting-for-input', isFollowed: true, need, ...over })
const paused = (over: Partial<SessionInfo> = {}, run: Parameters<typeof aBotsRun>[0] = {}): SessionInfo => waiting('run-paused', {
  state: 'idle',
  run: aBotsRun({ paused: true, reason: 'The device does not answer', pause: { step: 'deploy', check: 'Is it switched on?' }, ...run }),
  ...over
})
const stopped = (over: Partial<SessionInfo> = {}): SessionInfo => waiting('stopped-unexpectedly', {
  look: 'stopped', state: 'exited', canReopen: true, ended: { at: T0, how: 'unexpected', cause: 'helper_gone', exitCode: null, signal: null }, ...over
})

function cardFor(bot: SessionInfo, refused?: Parameters<typeof cardOf>[1]): BotCard {
  const card = cardOf(bot, refused)
  assert.ok(card)
  return card
}

/** It leads to the desk, and nothing on it can be answered. */
function isForTheDesk(card: BotCard): boolean {
  return card.buttons.includes('desk') && card.replies.length === 0 && card.blocks.every(({ way }) => way === null)
}

export function cardChecks(): Definition[] {
  return [
    ['[R10-T1] each request that cannot be answered from outside leads to the desk', () => {
      const cards = {
        'a helper agent of Antigravity': waiting('permission', { client: 'agy', requests: [permission({ ofHelper: true, canAnswer: false, why: 'no_way' })] }),
        'a plan': waiting('permission', { requests: [permission({ about: 'plan', text: '', canAnswer: false, why: 'no_way' })] }),
        'a plan that claims to be answerable': waiting('permission', { requests: [permission({ about: 'plan', text: 'x' })] }),
        'a sign-in': waiting('auth'),
        'held by the app': waiting('question', { hold: 'app', isFollowed: undefined }),
        'an older helper': waiting('permission', { isFollowed: undefined }),
        'too long': waiting('question', { requests: [question({ text: null, questions: [], canAnswer: false, why: 'too_long' })] }),
        'let go for the terminal': waiting('question', { requests: [question({ canAnswer: false, why: 'at_desk' })] }),
        'neither a command nor a question': waiting('permission', { client: 'agy', requests: [permission({ about: 'other', canAnswer: false, why: 'no_way' })] })
      }
      for (const [name, bot] of Object.entries(cards)) assert.ok(isForTheDesk(cardFor(bot)), name)
    }],
    ['[R10-T2] a bot that is not connected offers no answer', () => {
      const card = cardFor(waiting('permission', { hold: 'none', look: 'not-connected', need: null, requests: [permission()] }))
      assert.match(card.lines.join(), /started without the session helper/)
      assert.deepEqual([card.blocks, card.replies, card.buttons], [[], [], []])
    }],
    ['[R10-T3] the approval of a plan has its own words', () => {
      const card = cardFor(waiting('permission', { job: 'planner', requests: [permission({ about: 'plan', text: '', canAnswer: false })] }))
      assert.equal(card.headline, 'It has a plan for you to approve.')
    }],
    ['[R10-T4] a bot that works with the user shows that it waits and what it was doing', () => {
      const cards = (['rd', null] as const).map((step) => cardFor(waiting('stopped-turn', { job: 'planner', step })))
      assert.deepEqual(cards.map(({ headline, lines, buttons }) => [headline, lines, buttons[0]]), [
        ['Waiting for you', ['It stopped while writing the RD. Go to its desk to talk it through.'], 'desk'],
        ['Waiting for you', ['It stopped. Go to its desk to talk it through.'], 'desk']
      ])
    }],
    ['a question and a sign-in say what the bot was doing', () => {
      const lines = (['question', 'auth'] as const).map((need) => cardFor(waiting(need, { job: 'planner', step: 'rd' })).lines)
      assert.deepEqual(lines, [
        ['It has a question while writing the RD. Go to its desk to talk it through.'], ['It asks you to sign in while writing the RD. Go to its desk to do that.']
      ])
    }],
    ['the words of the cards and their buttons stand in one file', () => {
      const words = [...Object.values(REQUEST_BUTTONS), CARD_BUTTONS.desk, CARD_BUTTONS.open, NO_WORK_YET, ...Object.values(CARD_HEADLINES), 'needs your permission', 'also stops what']
      for (const file of ['renderer/bots/BotRequests.tsx', 'renderer/bots/CrewCards.tsx', 'shared/bots/botCard.ts', 'shared/bots/botWork.ts']) {
        const source = readFileSync(join(DESKTOP_ROOT, 'src', file), 'utf8')
        for (const word of words) assert.ok(![`>${word}<`, `'${word}'`, `\`${word}`].some((written) => source.includes(written)), `${file}: ${word}`)
      }
      assert.deepEqual([REQUEST_BUTTONS, CARD_BUTTONS.desk, CARD_BUTTONS.open], [{ allow: 'Allow once', deny: 'Deny', answer: 'Answer' }, 'Go to its desk', 'Open'])
    }],
    ['[R10-T5] the question of a planner has no words and no answers on its card', () => {
      const card = cardFor(waiting('question', { job: 'planner' }))
      assert.equal(card.headline, 'Waiting for you')
      assert.ok(isForTheDesk(card) && card.blocks.length === 0)
    }],
    ['[R10-T6] every job gets the request for a permission', () => {
      for (const job of ['planner', 'review', 'factory'] as const) {
        const [block] = cardFor(waiting('permission', { job, requests: [permission()] })).blocks
        assert.deepEqual([block.text, block.way], ['npm test', 'permission'])
      }
    }],
    ['[R10-T7] the headline of a permission says what it is about', () => {
      const asked = [permission(), permission({ about: 'edit' }), permission({ about: 'other' }), permission({ ofHelper: true })]
      assert.deepEqual(asked.map((request) => cardFor(waiting('permission', { requests: [request] })).headline), [
        'It wants to run a command that needs your permission.', 'It wants to change a file and needs your permission.', 'It needs your permission.',
        'One of its helpers needs your permission.'
      ])
    }],
    ['[R10-T8] the whole command is shown with its line ends', () => {
      const command = Array.from({ length: 40 }, (_, at) => `echo ${at} \\`).join('\n')
      assert.equal(cardFor(waiting('permission', { requests: [permission({ text: command })] })).blocks[0].text, command)
    }],
    ['[R10-T9] what cannot be seen in a command is made visible', () => {
      const shown = visibleText('echo a\x1b[2K\u202etxt.exe')
      assert.equal(shown, 'echo a\\x1b[2K\\u202etxt.exe')
      assert.equal(visibleText('a\rb\r\nc\x9b\u2066\u200bd\0\u{e0041}'), 'a\\x0db\r\nc\\x9b\\u2066\\u200bd\\x00\\u{e0041}')
    }],
    ['[R10-T10] a normal text is not changed when it is made visible', () => {
      const text = "\techo 'Grüße, 在庫, \u{1f469}\u200d\u{1f4bb} ❤️'\n\tls | wc -l\n"
      assert.equal(visibleText(text), text)
    }],
    ['[R10-T11] a change to a file is shown as its path and what goes and comes', () => {
      const text = '/w/storefront/a.py\n-x = 1\n+x = 2'
      const { edit } = cardFor(waiting('permission', { requests: [permission({ about: 'edit', text })] })).blocks[0]
      assert.deepEqual([edit?.path, edit?.before, edit?.after], ['/w/storefront/a.py', 'x = 1', 'x = 2'])
      const several = editOf('/w/a.py\n@@\n-a\n+b\n@@\n-c\n+\x1bd')
      assert.deepEqual(several?.rows.map(({ kind, text: row }) => `${kind} ${row}`), ['note @@', 'gone a', 'new b', 'note @@', 'gone c', 'new \\x1bd'])
    }],
    ['[R10-T12] a change without an old text is shown plain', () => {
      const edit = editOf('/w/storefront/new.py\n+one\n+two\n+three')
      assert.deepEqual([edit?.path, edit?.before, edit?.after], ['/w/storefront/new.py', null, 'one\ntwo\nthree'])
      assert.equal(editOf('/w/a.py\nsomething else'), null)
      assert.equal(editOf(''), null)
    }],
    ['a note on a change is drawn also when nothing goes', () => {
      const plain = ['/w/a.py\n+one', '/w/a.py\n@@ this becomes the whole file @@\n+one', '/w/a.py\n-x\n+y'].map((text) => editOf(text)?.isPlain)
      assert.deepEqual(plain, [true, false, false])
      assert.match(readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/BotRequests.tsx'), 'utf8'), /isPlain\n +\? after\n +: rows\.map/)
      const styles = readFileSync(join(DESKTOP_ROOT, 'src/renderer/bots/crew.css'), 'utf8')
      assert.match(styles, /\.cfab-bot-request__text \{[^}]*white-space: pre-wrap;/)
    }],
    ['[R10-T13] a button does nothing before the card has stood still for half a second', () => {
      const stands = standing(null, 'p-1', '0 0', 0)
      assert.deepEqual([499, 501].map((now) => canBePressed(standing(stands, 'p-1', '0 0', now), now)), [false, true])
    }],
    ['[R10-T14] the half second starts again for a new request or a new place', () => {
      const stands = standing(null, 'p-1', '0 0', 0)
      for (const [id, place] of [['p-2', '0 0'], ['p-1', '0 80']]) {
        const next = standing(stands, id, place, 2000)
        assert.deepEqual([2499, 2501].map((now) => canBePressed(standing(next, id, place, now), now)), [false, true])
      }
    }],
    ['[R10-T15] one question with one choice is answered by the click on a choice', () => {
      assert.equal(isAnsweredByClick([COLOUR]), true)
      assert.deepEqual(answerOf(choose(emptyForm([COLOUR]), 0, 1, COLOUR)), { questions: [{ choices: [1], own: null }] })
    }],
    ['[R10-T16] several questions or choices need one button', () => {
      assert.deepEqual([[COLOUR, COLOUR], [SIZES]].map(isAnsweredByClick), [false, false])
      const twice = choose(choose(choose(emptyForm([SIZES]), 0, 1, SIZES), 0, 0, SIZES), 0, 1, SIZES)
      assert.deepEqual(answerOf(twice), { questions: [{ choices: [0], own: null }] })
    }],
    ['[R10-T17] an answer is there only when every question has one', () => {
      const first = choose(emptyForm([COLOUR, SIZES]), 0, 0, COLOUR)
      assert.deepEqual([first, writeOwn(first, 1, '   '), writeOwn(first, 1, 'later')].map((form) => answerOf(form) !== null), [false, false, true])
      assert.equal(answerOf([]), null)
    }],
    ['[R10-T18] own words replace the choices of their question', () => {
      const form = writeOwn(choose(emptyForm([COLOUR]), 0, 0, COLOUR), 0, 'the south store')
      assert.deepEqual(answerOf(form), { questions: [{ choices: [], own: 'the south store' }] })
    }],
    ['[R10-T19] own words above the limit cannot be sent', () => {
      assert.deepEqual([4000, 4001].map((length) => answerOf(writeOwn(emptyForm([COLOUR]), 0, 'x'.repeat(length))) !== null), [true, false])
    }],
    ['[R10-T20] several helper agents that ask have one card with a block for each', () => {
      const requests = [3, 1, 2].map((at) => permission({ id: `p-${at}`, ofHelper: true, since: T0 + at }))
      const { blocks } = cardFor(waiting('permission', { requests }))
      assert.deepEqual(blocks.map(({ id, way }) => [id, way]), [['p-1', 'permission'], ['p-2', 'permission'], ['p-3', 'permission']])
    }],
    ['[R10-T21] sending one block leaves the others usable', () => {
      const sent = sending(new Map(), 'p-2')
      assert.deepEqual(['p-1', 'p-2', 'p-3'].map((id) => isFree(sent, id)), [true, false, true])
      assert.equal(isFree(answered(sent, 'p-2', null), 'p-2'), false)
    }],
    ['[R10-T22] a refused answer is said on the card with what is true now', () => {
      const said = 'It was answered elsewhere.'
      assert.equal(isFree(answered(sending(new Map(), 'p-1'), 'p-1', said), 'p-1'), true)
      const card = cardFor(waiting('permission', { requests: [permission({ id: 'p-2' })] }), { answer: said })
      assert.deepEqual([card.lines, card.blocks.map(({ id, way }) => [id, way])], [[said], [['p-2', 'permission']]])
      assert.equal(cardFor(waiting('question'), { answer: said }).lines[0], said)
    }],
    ['[R10-T23] Deny says what it also does only for Antigravity', () => {
      const words = (['agy', 'claude'] as const).map((client) => cardFor(waiting('permission', { client, requests: [permission()] })).blocks[0].denyTooltip)
      assert.deepEqual(words, ['This also stops what it is doing.', undefined])
    }],
    ['[R10-T24] a paused run shows its reason, its step, what to check and three replies', () => {
      const card = cardFor(paused())
      assert.deepEqual([card.headline, card.lines, card.pause.map(({ text }) => text)], ['The run is paused', ['The device does not answer'], ['deploy', 'Is it switched on?']])
      assert.deepEqual(card.replies.map(({ label, text }) => [label, text]), [['Resume', 'resume'], ['Skip testing', 'skip testing'], ['Cancel the run', 'cancel']])
    }],
    ['[R10-T25] the page of the run and the card have the same replies', () => {
      assert.deepEqual(REPLIES.map(({ text }) => text), ['resume', 'skip testing', 'cancel'])
      for (const file of ['factory/PausePanel.tsx', 'factory/useResumeInTerminal.ts']) {
        const source = readFileSync(join(DESKTOP_ROOT, 'src/renderer', file), 'utf8')
        assert.ok(source.includes('REPLIES.map') && !source.includes('skip testing'), file)
      }
    }],
    ['[R10-T26] only cancelling a run is asked once more', () => {
      assert.deepEqual(REPLIES.map(({ asksFirst }) => asksFirst), [false, false, true])
    }],
    ['[R10-T27] a reply that cannot be sent takes the reply buttons away', () => {
      const cards = [
        cardFor(paused({ isFollowed: undefined })), cardFor(paused({ requests: [permission()] })),
        cardFor(paused(), { reply: notSentText('typed', 'reply') })
      ]
      assert.deepEqual(cards.map(({ replies, buttons, lines }) => [replies.length, buttons, lines.length]), [[0, ['desk'], 2], [0, ['desk'], 2], [0, ['desk'], 2]])
      assert.equal(cards[2].lines[1], 'Someone typed in it, so nothing was sent.')
    }],
    ['[R10-T28] a reply that was typed and not sent says so', () => {
      const { lines } = cardFor(paused(), { reply: notSentText('unclear', 'reply') })
      assert.equal(lines.at(-1), 'It was typed but not sent, because the prompt held something else. Go to its desk.')
    }],
    ['[R10-T29] a paused run without its bot is resumed', () => {
      const card = cardFor(paused({ look: 'ended', need: null, state: 'exited' }))
      assert.deepEqual([card.buttons, card.replies], [['resume-run'], []])
    }],
    ['[R10-T31] a run that stopped or failed has its words', () => {
      const cards = [
        cardFor(waiting('run-stopped', { run: aBotsRun() })), cardFor(waiting('run-failed', { run: aBotsRun({ status: 'failed', reason: 'No contract' }) })),
        cardFor(waiting('run-failed', { job: 'index', index: { mapped: 0, total: null, reason: 'It was given up.' } }))
      ]
      assert.deepEqual(cards.map(({ headline }) => headline), ['It stopped before its run was finished', 'The run failed', 'The index failed'])
      assert.deepEqual(cards.slice(1).map(({ lines, buttons }) => [lines, buttons.includes('dismiss')]), [[['No contract'], true], [['It was given up.'], true]])
    }],
    ['[R10-T32] set to resting is offered for a stop only', () => {
      const needs: BotNeed[] = ['stopped-turn', 'quiet', 'run-stopped', 'permission', 'question', 'run-paused']
      assert.deepEqual(needs.map((need) => botMenu(waiting(need)).some(({ key }) => key === 'rest')), [true, true, true, false, false, false])
      assert.deepEqual(needs.map((need) => cardFor(waiting(need)).buttons.includes('rest')), [true, true, true, false, false, false])
    }],
    ['[R10-T33] a factory bot that stopped unexpectedly offers its run', () => {
      const bots = [stopped({ id: 'a', run: aBotsRun() }), stopped({ id: 'b', run: aBotsRun({ id: 'r2', paused: true }) })]
      const [shared] = stoppedTogether(bots)
      assert.equal(shared.bots.length, 2)
      for (const bot of [...bots, ...shared.bots]) assert.deepEqual(cardFor(bot).buttons, ['reopen', 'resume-run', 'dismiss'])
    }],
    ['[R10-T34] no run is offered where none can be resumed', () => {
      const bots = [
        stopped({ run: aBotsRun({ canResume: false }) }), stopped(), stopped({ run: aBotsRun({ status: 'completed', canResume: false }) }),
        stopped({ job: 'planner', run: aBotsRun() })
      ]
      for (const bot of bots) assert.deepEqual(cardFor(bot).buttons, ['reopen', 'dismiss'])
    }],
    ['[R10-T34] a stopped bot that cannot come back says why', () => {
      const cards = [false, null].map((isConversationThere) => cardFor(stopped({ canReopen: false, isConversationThere })))
      assert.deepEqual(cards.map(({ buttons }) => buttons), [['dismiss'], ['dismiss']])
      assert.equal(cards[0].lines[1], 'Its conversation is gone.')
      assert.match(cards[1].lines[1], /does not know its conversation/)
    }],
    ['[R10-T35] a reason that nobody knows leads to the desk', () => {
      assert.ok(isForTheDesk(cardFor(waiting('question', { requests: [question({ canAnswer: false, why: 'something_new' })] }))))
    }]
  ]
}
