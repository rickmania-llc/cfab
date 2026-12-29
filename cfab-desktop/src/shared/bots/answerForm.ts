// What the user has chosen on a card so far, and when it may be sent.

import type { BotAnswer, BotQuestion } from '../ipc'
import { CARD_STANDS_MS, OWN_WORDS_LIMIT } from '../sessionLimits'

export interface ChosenForQuestion {
  choices: number[]
  /** Words of one's own, which stand in place of the choices. Null while they are not wanted. */
  own: string | null
}

/** One for each question. */
export type AnswerForm = readonly ChosenForQuestion[]

export function emptyForm(questions: readonly BotQuestion[]): AnswerForm {
  return questions.map(() => ({ choices: [], own: null }))
}

function changed(form: AnswerForm, at: number, next: ChosenForQuestion): AnswerForm {
  return form.map((each, index) => (index === at ? next : each))
}

export function choose(form: AnswerForm, at: number, choice: number, { several }: Pick<BotQuestion, 'several'>): AnswerForm {
  const { choices } = form[at]
  if (!several) return changed(form, at, { choices: [choice], own: null })
  const next = choices.includes(choice) ? choices.filter((each) => each !== choice) : [...choices, choice].sort((one, other) => one - other)
  return changed(form, at, { choices: next, own: null })
}

export function writeOwn(form: AnswerForm, at: number, own: string): AnswerForm {
  return changed(form, at, { choices: [], own })
}

/** A single question that takes one choice needs no button of its own. */
export function isAnsweredByClick(questions: readonly BotQuestion[]): boolean {
  return questions.length === 1 && !questions[0].several
}

/** Null while a question has no answer or one that is too long. */
export function answerOf(form: AnswerForm): BotAnswer | null {
  const questions = form.map(({ choices, own }) => ({ choices, own: own === null ? null : own.trim() }))
  const isWhole = questions.length > 0 && questions.every(({ choices, own }) => (own === null ? choices.length > 0 : own !== '' && own.length <= OWN_WORDS_LIMIT))
  return isWhole ? { questions } : null
}

/** A request at a place on the page, and since when it has stood there. */
export interface Standing {
  id: string
  place: string
  since: number
}

export function standing(before: Standing | null, id: string, place: string, now: number): Standing {
  return before?.id === id && before.place === place ? before : { id, place, since: now }
}

/** A click that was meant for what stood there before must not hit this. */
export function canBePressed({ since }: Standing, now: number): boolean {
  return now - since >= CARD_STANDS_MS
}

/** What became of the blocks of a card: on its way, sent, or free to be answered. */
export type Sent = ReadonlyMap<string, 'sending' | 'sent'>

export function isFree(sent: Sent, id: string): boolean {
  return !sent.has(id)
}

export function sending(sent: Sent, id: string): Sent {
  return new Map([...sent, [id, 'sending']])
}

/** A refused one can be answered again, if it is still there. */
export function answered(sent: Sent, id: string, refusal: string | null): Sent {
  const next = new Map(sent)
  if (refusal === null) next.set(id, 'sent')
  else next.delete(id)
  return next
}
