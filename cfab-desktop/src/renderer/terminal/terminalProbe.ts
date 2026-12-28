// Asks a terminal outside the visible page what this window's terminals can do, once and after each change of look.
import { Terminal } from '@xterm/xterm'
import type { TerminalFacts } from '../../shared/ipc'
import { FACT_QUESTIONS, FactCollector } from '../../shared/terminalFacts'
import { getEffectiveAppearance, subscribeAppearance } from '../components/shared/appearanceRuntime'
import { terminalOptionsFor } from './terminalAppearance'

let known: TerminalFacts | null = null
let isStarted = false

function ask(): void {
  const place = document.createElement('div')
  place.setAttribute('aria-hidden', 'true')
  // The colours are only answered by a terminal that is in the document.
  Object.assign(place.style, { position: 'fixed', left: '-10000px', top: '0', width: '800px', height: '400px' })
  place.inert = true
  document.body.append(place)
  const terminal = new Terminal(terminalOptionsFor(getEffectiveAppearance()))
  const collector = new FactCollector()
  terminal.open(place)
  terminal.onData((reply) => {
    collector.hear(reply)
    if (!collector.complete) return
    known = collector.known
    void window.cfab.sessions.setFacts(known).catch(() => {})
    // Not from inside its own callback.
    setTimeout(() => {
      terminal.dispose()
      place.remove()
    })
  })
  terminal.write(FACT_QUESTIONS)
}

/** Null until the first answer is there; the views that are open then get it from the main process. */
export function terminalFacts(): TerminalFacts | null {
  if (!isStarted) {
    isStarted = true
    subscribeAppearance(ask)
    ask()
  }
  return known
}
