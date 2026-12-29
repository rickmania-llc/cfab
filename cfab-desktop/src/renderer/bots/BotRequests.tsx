import { useLayoutEffect, useRef, useState } from 'react'
import type { BotAnswer, SessionInfo } from '../../shared/ipc'
import {
  answerOf, answered, canBePressed, choose, emptyForm, isAnsweredByClick, isFree, sending, standing, writeOwn, type AnswerForm, type Sent, type Standing
} from '../../shared/bots/answerForm'
import type { CardBlock } from '../../shared/bots/botCard'
import { REQUEST_BUTTONS, UNKNOWN_WHETHER } from '../../shared/bots/botText'
import { cx } from '../components/shared/classNames'

export interface BotRequestsProps {
  bot: SessionInfo
  blocks: readonly CardBlock[]
  /** What came back when an answer was not taken, or null once a new one is on its way. */
  onRefused: (reason: string | null) => void
}

/** What a bot asks, each with its own buttons. */
export function BotRequests({ bot, blocks, onRefused }: BotRequestsProps) {
  const [sent, setSent] = useState<Sent>(new Map())

  async function send(id: string, answer: BotAnswer): Promise<void> {
    if (!isFree(sent, id)) return
    setSent((now) => sending(now, id))
    onRefused(null)
    const refusal = await window.cfab.sessions.answer(bot.id, id, answer).catch(() => UNKNOWN_WHETHER)
    setSent((now) => answered(now, id, refusal))
    if (refusal !== null) onRefused(refusal)
  }

  return blocks.map((block) => (
    <RequestBlock key={block.id} block={block} hasHeadline={blocks.length > 1} isFree={isFree(sent, block.id)} onAnswer={(answer) => void send(block.id, answer)} />
  ))
}

interface RequestBlockProps {
  block: CardBlock
  hasHeadline: boolean
  isFree: boolean
  onAnswer: (answer: BotAnswer) => void
}

/** Where *element* stands on the page, however far that is scrolled. */
function placeOf(element: HTMLElement): string {
  let [x, y] = [0, 0]
  for (let each: HTMLElement | null = element; each; each = each.offsetParent as HTMLElement | null) {
    x += each.offsetLeft
    y += each.offsetTop
  }
  return `${x} ${y}`
}

function RequestBlock({ block, hasHeadline, isFree: isUsable, onAnswer }: RequestBlockProps) {
  const { id, headline, text, edit, questions, way, denyTooltip } = block
  const element = useRef<HTMLDivElement>(null)
  const stands = useRef<Standing | null>(null)

  function look(): Standing | null {
    if (element.current) stands.current = standing(stands.current, id, placeOf(element.current), performance.now())
    return stands.current
  }

  // After every drawing, because a card above may have gone and moved this one.
  useLayoutEffect(() => { look() })

  function answer(given: BotAnswer): void {
    const now = look()
    if (now && isUsable && canBePressed(now, performance.now())) onAnswer(given)
  }

  return (
    <div ref={element} className="cfab-bot-request" aria-busy={!isUsable}>
      {hasHeadline && <p className="cfab-bot-request__headline">{headline}</p>}
      {edit ? <ShownChange edit={edit} /> : text && <pre className="cfab-bot-request__text" tabIndex={0}>{text}</pre>}
      {way === 'permission' && (
        <div className="cfab-crew-card__actions">
          <button type="button" className="cfab-crew-button cfab-crew-button--needs-you" disabled={!isUsable} onClick={() => answer({ allow: true })}>{REQUEST_BUTTONS.allow}</button>
          <button type="button" className="cfab-crew-button" disabled={!isUsable} title={denyTooltip} onClick={() => answer({ allow: false })}>{REQUEST_BUTTONS.deny}</button>
        </div>
      )}
      {way === 'question' && <Questions id={id} questions={questions} isUsable={isUsable} onAnswer={answer} />}
      {way === null && questions.map((question) => <p key={question.text} className="cfab-bot-request__question">{question.text}</p>)}
    </div>
  )
}

const SIGNS = { gone: '-', new: '+', note: ' ' }

function ShownChange({ edit: { path, after, rows, isPlain } }: { edit: NonNullable<CardBlock['edit']> }) {
  return (
    <>
      <p className="cfab-bot-request__path">{path}</p>
      <pre className="cfab-bot-request__text" tabIndex={0}>
        {isPlain
          ? after
          : rows.map(({ kind, text }, at) => <span key={at} className={`cfab-bot-request__row cfab-bot-request__row--${kind}`}>{SIGNS[kind]}{text}{'\n'}</span>)}
      </pre>
    </>
  )
}

interface QuestionsProps {
  id: string
  questions: CardBlock['questions']
  isUsable: boolean
  onAnswer: (answer: BotAnswer) => void
}

function Questions({ id, questions, isUsable, onAnswer }: QuestionsProps) {
  const [form, setForm] = useState<AnswerForm>(() => emptyForm(questions))
  const isByClick = isAnsweredByClick(questions)
  const answer = answerOf(form)
  const isWriting = form.some(({ own }) => own !== null)

  function pick(at: number, choice: number): void {
    const next = choose(form, at, choice, questions[at])
    const whole = isByClick ? answerOf(next) : null
    if (whole) onAnswer(whole)
    else setForm(next)
  }

  return (
    <form onSubmit={(event) => { event.preventDefault(); if (answer) onAnswer(answer) }}>
      {questions.map((question, at) => {
        const { choices, own } = form[at]
        return (
          <fieldset key={at} className="cfab-bot-request__asked" disabled={!isUsable}>
            {question.header && <legend className="cfab-bot-request__header">{question.header}</legend>}
            <p className="cfab-bot-request__question">{question.text}</p>
            {question.choices.map(({ label, about }, choice) => (isByClick
              ? (
                <button key={choice} type="button" className="cfab-bot-request__choice" onClick={() => pick(at, choice)}>
                  <span>{label}</span>{about && <small>{about}</small>}
                </button>
              )
              : (
                <label key={choice} className="cfab-bot-request__choice">
                  <input type={question.several ? 'checkbox' : 'radio'} name={`${id}-${at}`} checked={choices.includes(choice)} onChange={() => pick(at, choice)} />
                  <span>{label}</span>{about && <small>{about}</small>}
                </label>
              )))}
            <button type="button" className={cx('cfab-bot-request__choice', own !== null && 'cfab-bot-request__choice--chosen')} onClick={() => setForm(writeOwn(form, at, own ?? ''))}>
              Something else
            </button>
            {own !== null && (
              <textarea autoFocus rows={2} aria-label={`Your answer to: ${question.text}`} value={own} onChange={(event) => setForm(writeOwn(form, at, event.target.value))} />
            )}
          </fieldset>
        )
      })}
      {(!isByClick || isWriting) && (
        <button type="submit" className="cfab-crew-button cfab-crew-button--needs-you" disabled={!answer || !isUsable}>{REQUEST_BUTTONS.answer}</button>
      )}
    </form>
  )
}
