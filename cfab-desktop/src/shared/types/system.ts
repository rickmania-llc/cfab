// What the app knows about its own install and the account's setup, shown in Settings > About.

export type SetupPhase =
  | 'checking'
  | 'current'
  | 'drifted'
  | 'never_set_up'
  | 'running'
  | 'held'
  | 'failed'
  | 'blocked'
  | 'unknown'

export type PrerequisiteName = 'claude' | 'codex' | 'agy' | 'git' | 'python3'

export interface Prerequisite {
  present: boolean
  path: string | null
}

export interface SetupDifference {
  component: string
  path: string
  kind: string
}

export interface SetupRecordView {
  cliVersion: string | null
  deployedAt: string | null
  origin: string | null
  commit: string | null
}

export interface SetupLastRun {
  at: string
  automatic: boolean
  ok: boolean
  written: number
  removed: number
  message: string | null
}

export interface SystemInfo {
  product: { version: string; packaged: boolean; commit: string | null; builtAt: string | null }
  cli: { executable: string; bundled: boolean; version: string | null }
  pathCli: { path: string; version: string | null } | null
  setup: {
    phase: SetupPhase
    message: string | null
    storeState: string | null
    migrationNeeded: boolean
    blockers: string[]
    inFlightRuns: string[]
    differences: SetupDifference[]
    record: SetupRecordView | null
    lastRun: SetupLastRun | null
  }
  prerequisites: Record<PrerequisiteName, Prerequisite>
  attention: string[]
}

export interface RunSetupOptions {
  /** Required to start setup while factory runs are in flight. */
  allowInFlight?: boolean
}

/** `refused` is set when runs are in flight and `allowInFlight` was not given; nothing ran. */
export interface RunSetupResult {
  ok: boolean
  refused?: { inFlightRuns: string[] }
  info: SystemInfo
}
