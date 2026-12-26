// The run monitor's Zustand store: one RunState per open run, updated through named actions. The watcher
// topic carries no payload, so `useFactoryWebSocket` diffs successive snapshot reads to decide which action
// fires; every value set here is read fresh from disk, never accumulated from a delta.
import { create } from 'zustand'
import type { LogEntry, RunState, RunStateSnapshot } from '../../shared/types/factory'

export const MAX_LOG_ENTRIES = 500

export interface FactoryStoreState {
  runs: Record<string, RunState>
  selectedRunId: string | null
  /** Runs whose first read found no run dir, typically cleaned up after their reports were recorded. */
  missingRuns: Record<string, true>
  onRunMissing: (runId: string) => void

  /** `run:connected`-equivalent -- the initial (or resubscribe) full snapshot read. Seeds `log: []`/`error: undefined` fresh (a genuinely new watch). */
  onRunConnected: (snapshot: RunStateSnapshot) => void
  /** `run:phase_changed`-equivalent -- sets `phase` (+ appends a visible log entry so the Live Log tab has real content to show for this transition). */
  onPhaseChanged: (runId: string, phase: string) => void
  /** Sets, never increments, the requirement fields from a fresh re-read. */
  onRequirementUpdated: (
    runId: string,
    fields: {
      requirements: RunStateSnapshot['requirements']
      requirements_completed: number
      requirements_total: number
      current_requirement_id: number | null
    }
  ) => void
  /** `run:completed`-equivalent -- absolute-sets every terminal-snapshot field; `current_requirement_id: null` (matches the port's own already-absolute `onRunCompleted`, R3 Notes). */
  onRunCompleted: (runId: string, snapshot: RunStateSnapshot) => void
  /** Sets `RunState.error` and appends a visible Live Log entry. */
  onRunError: (runId: string, error: { message: string; phase?: string }) => void
  /** Clears `RunState.error`, on a later clean terminal state or on cleanup. */
  clearRunError: (runId: string) => void
  /** Appends a `LogEntry` to `log`, honoring `MAX_LOG_ENTRIES` (oldest dropped) -- the one place every log-worthy transition funnels through. */
  appendLogEntry: (runId: string, entry: LogEntry) => void

  setSelectedRunId: (id: string | null) => void
  /** `ws_connected` means the run's watcher subscription is live; it stays true after the run ends, until the monitor closes. */
  setWsConnected: (runId: string, connected: boolean) => void
  removeRun: (runId: string) => void
}

function nowIso(): string {
  return new Date().toISOString()
}

function pushLog(log: readonly LogEntry[], entry: LogEntry): LogEntry[] {
  return log.length >= MAX_LOG_ENTRIES ? [...log.slice(1), entry] : [...log, entry]
}

/** The fallback `Event` `LogEntry` type (port SOURCE `LiveLogPanel.tsx` L31-35) -- every synthetic entry this store's diff-driven actions append uses it, since none of them is an actual `session:*` message (see the module header). */
function eventLogEntry(content: string): LogEntry {
  return { type: 'event', timestamp: nowIso(), content }
}

export const useFactoryStore = create<FactoryStoreState>((set, get) => ({
  runs: {},
  selectedRunId: null,
  missingRuns: {},

  onRunMissing: (runId) => {
    if (get().missingRuns[runId]) return
    set({ missingRuns: { ...get().missingRuns, [runId]: true } })
  },

  onRunConnected: (snapshot) => {
    const runState: RunState = {
      ...snapshot,
      log: [],
      ws_connected: true,
      last_seq: 0,
      error: undefined
    }
    const missingRuns = { ...get().missingRuns }
    delete missingRuns[snapshot.run_id]
    set({ runs: { ...get().runs, [snapshot.run_id]: runState }, missingRuns })
  },

  onPhaseChanged: (runId, phase) => {
    const { runs } = get()
    const run = runs[runId]
    if (!run || run.phase === phase) return
    set({
      runs: {
        ...runs,
        [runId]: {
          ...run,
          phase,
          log: pushLog(run.log, eventLogEntry(`Phase advanced to ${phase}`)),
          last_seq: run.last_seq + 1
        }
      }
    })
  },

  onRequirementUpdated: (runId, fields) => {
    const { runs } = get()
    const run = runs[runId]
    if (!run) return
    const completedDelta = fields.requirements_completed - run.requirements_completed
    const log =
      completedDelta > 0
        ? pushLog(
            run.log,
            eventLogEntry(`${fields.requirements_completed}/${fields.requirements_total} requirements complete`)
          )
        : run.log
    set({
      runs: {
        ...runs,
        [runId]: {
          ...run,
          requirements: fields.requirements,
          requirements_completed: fields.requirements_completed,
          requirements_total: fields.requirements_total,
          current_requirement_id: fields.current_requirement_id,
          log,
          last_seq: run.last_seq + 1
        }
      }
    })
  },

  onRunCompleted: (runId, snapshot) => {
    const { runs } = get()
    const run = runs[runId]
    if (!run) return
    set({
      runs: {
        ...runs,
        [runId]: {
          ...run,
          ...snapshot,
          current_requirement_id: null,
          log: pushLog(run.log, eventLogEntry(`Run ${snapshot.status}`)),
          last_seq: run.last_seq + 1
        }
      }
    })
  },

  onRunError: (runId, error) => {
    const { runs } = get()
    const run = runs[runId]
    if (!run) return
    set({
      runs: {
        ...runs,
        [runId]: {
          ...run,
          error,
          log: pushLog(run.log, eventLogEntry(error.phase ? `Error (${error.phase}): ${error.message}` : `Error: ${error.message}`)),
          last_seq: run.last_seq + 1
        }
      }
    })
  },

  clearRunError: (runId) => {
    const { runs } = get()
    const run = runs[runId]
    if (!run || !run.error) return
    set({ runs: { ...runs, [runId]: { ...run, error: undefined } } })
  },

  appendLogEntry: (runId, entry) => {
    const { runs } = get()
    const run = runs[runId]
    if (!run) return
    set({ runs: { ...runs, [runId]: { ...run, log: pushLog(run.log, entry) } } })
  },

  setSelectedRunId: (id) => set({ selectedRunId: id }),

  setWsConnected: (runId, connected) => {
    const { runs } = get()
    const run = runs[runId]
    if (!run) return
    set({ runs: { ...runs, [runId]: { ...run, ws_connected: connected } } })
  },

  removeRun: (runId) => {
    const { runs } = get()
    const rest = Object.fromEntries(Object.entries(runs).filter(([id]) => id !== runId))
    set({ runs: rest })
  }
}))
