// What an agent may ask a terminal and how the answers look, by the rules of the runtime's `questions.py`.
// Every text here is a string of bytes, one character each.

/* eslint-disable no-control-regex */
import type { TerminalFacts } from './ipc'

const END = '(?:\\x07|\\x1b\\\\)'
const TEXT = '[^\\x07\\x1b]*'

/** The whole reply, by what was asked. */
export const REPLIES = {
  background: new RegExp(`^\\x1b\\]11;${TEXT}${END}$`),
  foreground: new RegExp(`^\\x1b\\]10;${TEXT}${END}$`),
  cursor_colour: new RegExp(`^\\x1b\\]12;${TEXT}${END}$`),
  attributes: /^\x1b\[\?[\d;]*c$/,
  secondary: /^\x1b\[>[\d;]*c$/,
  version: new RegExp(`^\\x1bP>\\|${TEXT}\\x1b\\\\$`),
  keyboard: /^\x1b\[\?\d+u$/,
  mode: /^\x1b\[\?(\d{1,9});(\d)\$y$/,
  status: new RegExp(`^\\x1b\\]7501;${TEXT}${END}$`),
  cursor: /^\x1b\[\d+;\d+R$/,
  cursor_page: /^\x1b\[\?[\d;]+R$/,
  capability: new RegExp(`^\\x1bP[01][+$]r${TEXT}\\x1b\\\\$`),
  tertiary: new RegExp(`^\\x1bP!\\|${TEXT}\\x1b\\\\$`),
  palette: new RegExp(`^\\x1b\\]4;${TEXT}${END}$`),
  colour: new RegExp(`^\\x1b\\]1[3-9];${TEXT}${END}$`),
  graphics: new RegExp(`^(?:\\x1b_G${TEXT}\\x1b\\\\|\\x1b\\[\\?[\\d;]*S)$`),
  clipboard: new RegExp(`^\\x1b\\]52;${TEXT}${END}$`),
  scheme: /^\x1b\[\?997;\d+n$/
} satisfies Record<string, RegExp>

export type ReplyKind = keyof typeof REPLIES

const TEXT_FACTS = ['background', 'foreground', 'cursor_colour', 'attributes', 'secondary', 'version'] as const
const FACT_KINDS: readonly ReplyKind[] = [...TEXT_FACTS, 'mode', 'keyboard', 'status']

/** The questions a window passes on to its own terminal, because only that can answer them. */
export const PASSED_ON: ReadonlySet<string> = new Set([
  'cursor', 'cursor_page', 'capability', 'tertiary', 'palette', 'colour', 'graphics', 'clipboard', 'scheme'
])

export const ASKED_MODES = [1, 7, 25, 1000, 1002, 1003, 1004, 1006, 1016, 1049, 2004, 2026, 2027, 2031, 2048]

/** The primary attributes come last: every terminal answers those, so their answer ends the waiting. */
export const FACT_QUESTIONS =
  '\x1b]11;?\x1b\\\x1b]10;?\x1b\\\x1b]12;?\x1b\\\x1b[?u\x1b[>q\x1b[>c\x1b]7501;?\x1b\\' +
  ASKED_MODES.map((mode) => `\x1b[?${mode}$p`).join('') +
  '\x1b[c'

/** Collects the answers to `FACT_QUESTIONS`. */
export class FactCollector {
  readonly known: TerminalFacts = {}
  complete = false

  /** Takes a reply whose kind is known. */
  take(kind: string, reply: string): void {
    const mode = kind === 'mode' ? REPLIES.mode.exec(reply) : null
    if (mode) {
      if (mode[2] !== '0') this.known.modes = [...(this.known.modes ?? []), Number(mode[1])]
    } else if (kind === 'keyboard' || kind === 'status') {
      this.known[kind] = true
    } else {
      const text = TEXT_FACTS.find((each) => each === kind)
      if (text) this.known[text] = reply
    }
    if (kind === 'attributes') this.complete = true
  }

  /** Takes a reply that nobody has sorted yet; what is no fact is passed over. */
  hear(reply: string): void {
    const kind = FACT_KINDS.find((each) => REPLIES[each].test(reply))
    if (kind) this.take(kind, reply)
  }
}

/** Facts that came in a message, without anything that has not the form of a fact. */
export function cleanFacts(given: unknown): TerminalFacts {
  const found: TerminalFacts = {}
  if (typeof given !== 'object' || given === null) return found
  const facts = given as Record<string, unknown>
  for (const kind of TEXT_FACTS) {
    const value = facts[kind]
    if (typeof value === 'string' && REPLIES[kind].test(value)) found[kind] = value
  }
  for (const kind of ['keyboard', 'status'] as const) if (facts[kind] === true) found[kind] = true
  if (Array.isArray(facts.modes)) found.modes = facts.modes.filter((mode) => Number.isInteger(mode))
  return found
}
