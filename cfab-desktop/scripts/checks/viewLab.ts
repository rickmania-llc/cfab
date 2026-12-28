import type { SessionViewArgs, SessionViewRole } from '../../src/shared/ipc'
import type { ThrowawayAccount } from '../throwawayAccount'
import { Lab, settled, type LabOptions } from './doubles'
import { HandWindow, MadeUpHelper, type HelperSide } from './madeUpHelper'
import { SID } from './fixtures'

export const FACTS = { background: '\x1b]11;rgb:1e1e/1e1e/2e2e\x1b\\', attributes: '\x1b[?62;22;52c', keyboard: true, modes: [2004, 2026] } as const

export function viewArgs(key: string, over: Partial<SessionViewArgs> = {}): SessionViewArgs {
  return { key, cols: 120, rows: 40, px: [1200, 800], facts: { ...FACTS, modes: [...FACTS.modes] }, ...over }
}

export interface OpenViewOptions {
  id?: string
  key?: string
  role?: SessionViewRole
  window?: HandWindow
  helper?: MadeUpHelper
  args?: Partial<SessionViewArgs>
  /** Changes the record. */
  over?: Record<string, unknown>
}

/** One view of one bot, joined unless its helper does not answer. */
export class OpenView {
  readonly lab: Lab
  readonly id: string
  readonly key: string
  readonly window: HandWindow
  readonly helper: MadeUpHelper

  constructor(lab: Lab, id: string, key: string, window: HandWindow, helper: MadeUpHelper) {
    this.lab = lab
    this.id = id
    this.key = key
    this.window = window
    this.helper = helper
  }

  get side(): HelperSide {
    return this.helper.side
  }

  type(text: string): void {
    this.lab.directory.write(this.id, this.window.contents, text)
  }

  detach(key: string | undefined = this.key): void {
    this.lab.directory.detachView(this.id, this.window.contents, key)
  }

  drawn(bytes: number): void {
    this.lab.directory.recordAck(this.id, this.window.contents, bytes)
  }
}

export async function openView(lab: Lab, options: OpenViewOptions = {}): Promise<OpenView> {
  const { id = SID, key = 'k1', role = 'interactive', window = new HandWindow() } = options
  const known = [...lab.helpers].find(([socket]) => socket === `/r/${id}.sock`)?.[1]
  const helper = known ?? lab.bot(id, options.over, options.helper)
  if (!known) lab.store.readAll()
  lab.directory.attachView(id, window.contents, role, viewArgs(key, options.args))
  await settled()
  return new OpenView(lab, id, key, window, helper)
}

export async function aView(account: ThrowawayAccount, options: OpenViewOptions = {}, lab: LabOptions = {}): Promise<OpenView> {
  return openView(await new Lab(account, lab).begin(), options)
}
