// What a bot asks, from the form its helper sends to the one that the screens read.

import { asArray, asNumber, asObject, asString } from '../guards'
import type { BotAnswer, BotHelper, BotJob, BotQuestion, BotRequest, SessionInfo } from '../ipc'
import { worksWithYou } from './botStatus'

type Json = Record<string, unknown>

/** A time as the runtime writes it, in seconds or as text; 0 for one that is none. */
export function momentOf(value: unknown): number {
  const seconds = asNumber(value)
  if (seconds !== null) return Math.round(seconds * 1000)
  return Date.parse(asString(value) ?? '') || 0
}

function questionOf(given: unknown): BotQuestion | null {
  const found = asObject(given)
  const text = asString(found?.text)
  if (!found || text === null || !Array.isArray(found.choices)) return null
  const choices = found.choices.map((each) => ({ label: asString(asObject(each)?.label), about: asString(asObject(each)?.about) ?? '' }))
  if (choices.some(({ label }) => label === null)) return null
  return { header: asString(found.header) ?? '', text, choices: choices as BotQuestion['choices'], several: found.several === true }
}

function questionsOf(input: Json | null): BotQuestion[] {
  const questions = asArray(input?.questions).map(questionOf)
  return questions.every((each) => each !== null) ? questions : []
}

const ABOUTS = ['command', 'edit', 'plan', 'other'] as const

/** Null for what cannot be told apart from others. What is not understood stays, but nobody can answer it here. */
function requestOf(given: unknown): BotRequest | null {
  const found = asObject(given)
  const id = asString(found?.request)
  if (!found || !id || (found.kind !== 'permission' && found.kind !== 'question')) return null
  const { kind } = found
  const input = asObject(found.input)
  const questions = kind === 'question' ? questionsOf(input) : []
  const text = kind === 'question' ? (questions[0]?.text ?? null) : asString(input?.text)
  return {
    id,
    kind,
    text,
    about: kind === 'permission' ? (ABOUTS.find((about) => about === input?.about) ?? 'other') : null,
    questions,
    ofHelper: asObject(found.of) !== null,
    since: momentOf(found.since),
    canAnswer: found.can_answer === true && text !== null,
    why: asString(found.why)
  }
}

export function requestsOf(given: unknown): BotRequest[] {
  return asArray(given).flatMap((each) => requestOf(each) ?? [])
}

export function helpersOf(given: unknown): BotHelper[] {
  return asArray(given).flatMap((each) => {
    const found = asObject(each)
    const id = asString(found?.id)
    return id ? [{ id, title: asString(found?.title) ?? '', since: momentOf(found?.since) }] : []
  })
}

/** What a window may have. Questions of a bot that is talked with are read at its desk, and of one without a job nobody knows. */
export function requestsFor(job: BotJob | null, requests: BotRequest[]): BotRequest[] {
  return job === null || worksWithYou(job) ? requests.filter(({ kind }) => kind !== 'question') : requests
}

/** Only what an answer is made of goes on, whatever a window sends; null for what is none. */
export function cleanAnswer(given: unknown): BotAnswer | null {
  const answer = asObject(given)
  if (typeof answer?.allow === 'boolean') return { allow: answer.allow }
  if (!Array.isArray(answer?.questions) || answer.questions.length === 0) return null
  const questions = answer.questions.map((each) => {
    const found = asObject(each)
    return { choices: asArray(found?.choices).filter((choice): choice is number => Number.isInteger(choice)), own: asString(found?.own) }
  })
  return { questions }
}

/** The text by which two states of a bot are compared: a request is known by its ID, however long it is. */
export function comparable(session: SessionInfo): string {
  return JSON.stringify({
    ...session,
    requests: session.requests.map(({ id, canAnswer, why, ofHelper }) => [id, canAnswer, why, ofHelper]),
    helpers: session.helpers.map(({ id, title }) => [id, title])
  })
}
