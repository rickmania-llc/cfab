// The Settings section Sessions without its looks: what each state says, what is asked, and one change at a time.
import type { SessionSetup, SessionSetupAnswer, SessionSetupApi } from '../ipc'

export interface SwitchRow {
  name: string
  text: string
}

export interface SwitchTable {
  isOn: boolean
  canMove: boolean
  rows: SwitchRow[]
}

const ONLY_HERE = 'Only in this app. Sessions started in a terminal end with it.'

function onRows({ startupLine: { state, file } }: SessionSetup, held: number): SwitchRow[] {
  switch (state) {
    case 'present':
      return [
        { name: 'Now', text: `On. ${held === 0 ? 'No session is' : held === 1 ? '1 session is' : `${held} sessions are`} running.` },
        { name: 'Start-up line', text: `In ${file}` },
        { name: 'Open terminals', text: 'A terminal that was open before you turned this on has to be opened again.' }
      ]
    case 'missing':
      return [{ name: 'Now', text: ONLY_HERE }, { name: 'Missing', text: `The start-up line in ${file}` }]
    case 'changed':
      return [{ name: 'Now', text: ONLY_HERE }, { name: 'Missing', text: `The start-up line in ${file} is there, but it was changed.` }]
    case 'damaged':
      return [
        { name: 'Now', text: ONLY_HERE },
        { name: 'Start-up line', text: `${file} holds only one of the two markers of the cfab sessions block. Take the block's lines out by hand, then turn this on.` }
      ]
    case 'no_line_for_shell':
      return [
        { name: 'Now', text: 'On, in this app.' },
        { name: 'Start-up line', text: 'There is none for this shell, only for bash and zsh, so terminals start sessions directly.' }
      ]
  }
}

function offRows({ startupLine: { state, file } }: SessionSetup, held: number): SwitchRow[] {
  const rows = [{ name: 'Now', text: 'Off. New sessions end with their window.' }]
  if (held === 1) rows.push({ name: 'Still running', text: '1 session that was already going. It stays until you end it.' })
  if (held > 1) rows.push({ name: 'Still running', text: `${held} sessions that were already going. They stay until you end them.` })
  if (state === 'present') rows.push({ name: 'Start-up line', text: `Stays in ${file} and does nothing while this is off.` })
  return rows
}

/** `held` counts the held sessions that run. */
export function switchTable(setup: SessionSetup | null, held: number): SwitchTable {
  if (!setup) return { isOn: false, canMove: false, rows: [] }
  if (!setup.isSetUp) return { isOn: false, canMove: false, rows: [{ name: 'Now', text: `Not set up. Reason: ${setup.reason}.` }] }
  if (setup.helper === 'off') return { isOn: false, canMove: true, rows: offRows(setup, held) }
  const { state } = setup.startupLine
  return { isOn: state === 'present' || state === 'no_line_for_shell', canMove: true, rows: onRows(setup, held) }
}

export interface LineQuestion {
  title: string
  file: string
  lines: string[]
}

/** What has to be asked before the app turns sessions on: only when that writes to the start-up file. */
export function lineQuestion({ startupLine: { state, file, lines } }: SessionSetup): LineQuestion | null {
  if ((state !== 'missing' && state !== 'changed') || !file || !lines) return null
  return { title: state === 'missing' ? `Add these lines to ${file}?` : `Put these lines right in ${file}?`, file, lines }
}

export interface SwitchView extends SessionSetupAnswer {
  question: LineQuestion | null
  isBusy: boolean
}

export class SessionSwitch {
  view: SwitchView = { setup: null, error: null, question: null, isBusy: false }
  private readonly calls: SessionSetupApi
  private readonly onChange: (view: SwitchView) => void

  constructor(calls: SessionSetupApi, onChange: (view: SwitchView) => void = () => {}) {
    this.calls = calls
    this.onChange = onChange
  }

  load(): Promise<void> {
    return this.run(() => this.calls.get())
  }

  async move(): Promise<void> {
    const { setup, isBusy } = this.view
    const { isOn, canMove } = switchTable(setup, 0)
    if (!setup || !canMove || isBusy) return
    if (isOn) return this.run(() => this.calls.turnOff())
    const question = lineQuestion(setup)
    if (question) return this.show({ question })
    return this.run(() => this.calls.turnOn())
  }

  async answer(isYes: boolean): Promise<void> {
    if (!this.view.question) return
    this.show({ question: null })
    if (isYes) await this.run(() => this.calls.turnOn())
  }

  setLeaveKey(key: string): Promise<void> {
    return this.run(() => this.calls.setLeaveKey(key))
  }

  private async run(call: () => Promise<SessionSetupAnswer>): Promise<void> {
    if (this.view.isBusy) return
    this.show({ isBusy: true, question: null })
    const answer = await call().catch((error: unknown) => ({ setup: null, error: error instanceof Error ? error.message : String(error) }))
    this.show({ ...answer, isBusy: false })
  }

  private show(change: Partial<SwitchView>): void {
    this.view = { ...this.view, ...change }
    this.onChange(this.view)
  }
}
