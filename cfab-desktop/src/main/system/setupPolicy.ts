// When the app runs `cfab setup` by itself: a pure decision over the check, so the harness can load it without Electron.

import type { Prerequisite, PrerequisiteName, SetupDifference, SetupPhase, SetupRecordView } from '../../shared/types/system'

export interface SetupCheck {
  state: 'never_set_up' | 'current' | 'drifted'
  storeState: string | null
  storeReason: string | null
  migrationNeeded: boolean
  blockers: string[]
  inFlightRuns: string[]
  differences: SetupDifference[]
  record: SetupRecordView | null
  prerequisites: Record<PrerequisiteName, Prerequisite>
}

export type CheckOutcome = { ok: true; check: SetupCheck } | { ok: false; message: string }

export interface PolicyInput {
  check: CheckOutcome
  bundled: boolean
  appVersion: string
  recordedVersion: string | null
  /** The store is the cfab folder Settings names, not the account's own. */
  storeOverridden: boolean
}

export interface SetupDecision {
  phase: SetupPhase
  message: string | null
  /** Setup should run now. */
  run: boolean
  /** appVersion should be recorded without a run. */
  record: boolean
}

export const PREREQUISITE_NAMES: PrerequisiteName[] = ['claude', 'codex', 'agy', 'git', 'python3']
const STATES = new Set(['never_set_up', 'current', 'drifted'])
export const OVERRIDE_NEEDS_MIGRATION =
  'this is the cfab folder set in Settings and setup would migrate it, so setup did not start by itself'

/** The rows of the decision table, in order; the first that matches wins. */
export function decideSetup(input: PolicyInput): SetupDecision {
  const none = { run: false, record: false }
  if (!input.check.ok) return { phase: 'unknown', message: input.check.message, ...none }
  const check = input.check.check
  if (!input.bundled) return { phase: check.state, message: null, ...none }
  if (check.storeState === 'unsupported') return { phase: 'blocked', message: check.storeReason, ...none }
  if (check.state === 'current') {
    return { phase: 'current', message: null, run: false, record: input.recordedVersion !== input.appVersion }
  }
  // Migrating moves the folder behind a link, so a store the person pointed Settings at is only migrated on request.
  if (input.storeOverridden && check.migrationNeeded) {
    return { phase: check.state, message: OVERRIDE_NEEDS_MIGRATION, ...none }
  }
  if (check.state === 'never_set_up' || input.recordedVersion !== input.appVersion) {
    if (check.inFlightRuns.length > 0) {
      return { phase: 'held', message: `factory runs are in flight: ${check.inFlightRuns.join(', ')}`, ...none }
    }
    return { phase: 'running', message: null, run: true, record: false }
  }
  return { phase: 'drifted', message: null, ...none }
}

const asString = (value: unknown): string | null => (typeof value === 'string' ? value : null)
const asObject = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {}

/** A blocker or run id is a string or an object carrying one; anything else is shown as JSON. */
export function describeItem(item: unknown): string {
  if (typeof item === 'string') return item
  const obj = asObject(item)
  return asString(obj.detail) ?? asString(obj.message) ?? asString(obj.run_id) ?? JSON.stringify(item)
}

/** The `data` of `setup --check`, or null when it is not a check this app understands. */
export function parseSetupCheck(data: unknown): SetupCheck | null {
  const root = asObject(data)
  const state = asString(root.state)
  if (!state || !STATES.has(state)) return null
  const store = asObject(root.store)
  const migration = asObject(store.migration)
  const prerequisites = {} as Record<PrerequisiteName, Prerequisite>
  for (const name of PREREQUISITE_NAMES) {
    const entry = asObject(asObject(root.prerequisites)[name])
    prerequisites[name] = { present: entry.present === true, path: asString(entry.path) }
  }
  const record = root.record === null || root.record === undefined ? null : asObject(root.record)
  const payload = asObject(record?.payload)
  return {
    state: state as SetupCheck['state'],
    storeState: asString(store.state),
    storeReason: asString(store.reason),
    migrationNeeded: migration.needed === true,
    blockers: Array.isArray(migration.blockers) ? migration.blockers.map(describeItem) : [],
    inFlightRuns: Array.isArray(root.in_flight_runs) ? root.in_flight_runs.map(describeItem) : [],
    differences: Array.isArray(root.differences)
      ? root.differences.map((d) => {
          const obj = asObject(d)
          return { component: asString(obj.component) ?? '', path: asString(obj.path) ?? '', kind: asString(obj.kind) ?? '' }
        })
      : [],
    record: record
      ? {
          cliVersion: asString(record.cli_version),
          deployedAt: asString(record.deployed_at),
          origin: asString(payload.origin),
          commit: asString(payload.commit)
        }
      : null,
    prerequisites
  }
}
