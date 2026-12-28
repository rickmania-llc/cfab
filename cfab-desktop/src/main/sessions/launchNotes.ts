// What is known about the starts of this app, for the bots that a helper holds. The app's own have it in the registry.

import type { AgentLaunchMetadata, AgentLaunchStartupState, DefaultsSaveResult, SessionInfo } from '../../shared/ipc'
import type { Clock } from './held/clock'
import { LAUNCH_OBSERVATION_MS } from './held/limits'
import type { SessionRecordFile } from './held/record'
import { initialLaunchStartup, reduceLaunchStartup } from './launchStartupState'

interface Note {
  metadata: AgentLaunchMetadata
  startup?: AgentLaunchStartupState
  defaultsSave?: DefaultsSaveResult
  warnings?: string[]
}

export class LaunchNotes {
  private readonly clock: Clock
  private readonly onChanged: () => void
  private readonly notes = new Map<string, Note>()

  constructor(clock: Clock, onChanged: () => void) {
    this.clock = clock
    this.onChanged = onChanged
  }

  started(id: string, metadata: AgentLaunchMetadata): void {
    const note: Note = { metadata, startup: initialLaunchStartup(metadata, this.clock.now()) }
    this.notes.set(id, note)
    if (note.startup) this.clock.after(LAUNCH_OBSERVATION_MS, () => {
      note.startup = reduceLaunchStartup(note.startup, { type: 'observation-timeout', at: this.clock.now() })
      this.onChanged()
    })
  }

  has(id: string): boolean {
    return this.notes.has(id)
  }

  saved(id: string, defaultsSave: DefaultsSaveResult): void {
    const note = this.notes.get(id)
    if (note) note.defaultsSave = structuredClone(defaultsSave)
  }

  warn(id: string, warning: string): void {
    const note = this.notes.get(id)
    if (note) note.warnings = [warning, ...(note.warnings ?? [])]
  }

  /** Looked at with each change, because a report can be followed by another before a screen asks. */
  see(record: SessionRecordFile): void {
    const note = this.notes.get(record.id)
    if (!note?.startup) return
    const at = this.clock.now()
    if (record.ended) note.startup = reduceLaunchStartup(note.startup, { type: 'bot-ended', at })
    else if (record.status?.source === 'agent') note.startup = reduceLaunchStartup(note.startup, { type: 'agent-reported', at })
  }

  of(id: string): Pick<SessionInfo, 'launchMetadata' | 'launchStartup' | 'defaultsSave' | 'launchWarnings'> {
    const note = this.notes.get(id)
    if (!note) return {}
    return { launchMetadata: note.metadata, launchStartup: note.startup, defaultsSave: note.defaultsSave, launchWarnings: note.warnings }
  }
}
