// Follows the file by which `cfab sessions off` turns the helper off, also when a terminal does it.

import { existsSync } from 'node:fs'
import { basename, dirname } from 'node:path'
import type { Clock } from './clock'
import { FolderWatch, type StartWatch } from './folderWatch'

export class SwitchWatch {
  private readonly file: string
  private readonly onSwitched: () => void
  private readonly folder: FolderWatch
  private isOff = false

  constructor(file: string, start: StartWatch, clock: Clock, onSwitched: () => void) {
    this.file = file
    this.onSwitched = onSwitched
    const look = (): void => this.look()
    this.folder = new FolderWatch(dirname(file), start, clock, {
      onName: (name) => { if (name === basename(file)) look() },
      onWhole: look,
      onUnwatched: look
    })
  }

  start(): void {
    this.isOff = existsSync(this.file)
    this.folder.refresh()
  }

  stop(): void {
    this.folder.close()
  }

  /** One change of a file is told more than once. */
  private look(): void {
    const isOff = existsSync(this.file)
    if (isOff === this.isOff) return
    this.isOff = isOff
    this.onSwitched()
  }
}
