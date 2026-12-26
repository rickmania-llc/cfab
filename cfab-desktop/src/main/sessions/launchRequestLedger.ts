import { createHash, randomUUID } from 'node:crypto'
import type {
  AgentLaunchCommitResult,
  AgentLaunchPreparation,
  AgentLaunchRequestResult,
  AgentLaunchSource
} from '../../shared/agentLaunch'
import { LAUNCH_REQUEST_CLOSED } from '../../shared/agentLaunch'

const PREPARE_TTL_MS = 10 * 60 * 1000
const TOMBSTONE_TTL_MS = 24 * 60 * 60 * 1000
const MAX_PER_OWNER = 32
const MAX_GLOBAL = 256
const MAX_TERMINAL = 1_024

export type LedgerStatus = 'preparing' | 'prepared' | 'pending' | 'created' | 'preProcessFailed' | 'cancelled' | 'expired'

export interface LaunchLedgerEntry<Session> {
  requestId: string
  ownerId: number
  flowId: string
  sourceFingerprint: string
  source: AgentLaunchSource
  status: LedgerStatus
  createdAt: number
  updatedAt: number
  preparation?: AgentLaunchPreparation
  preparationPromise?: Promise<AgentLaunchPreparation>
  commitFingerprint?: string
  commitPromise?: Promise<AgentLaunchCommitResult<Session>>
  result?: AgentLaunchCommitResult<Session>
  sessionId?: string
  sessionRemovedAt?: number
}

export function fingerprint(value: unknown): string {
  return createHash('sha256').update(JSON.stringify(value)).digest('hex')
}

export class LaunchRequestLedger<Session> {
  private readonly now: () => number
  private readonly entries = new Map<string, LaunchLedgerEntry<Session>>()
  private readonly flows = new Map<string, string>()

  constructor(now: () => number = Date.now) {
    this.now = now
  }

  reservePrepare(ownerId: number, flowId: string, source: AgentLaunchSource): { entry: LaunchLedgerEntry<Session>; joined: boolean } {
    this.sweep()
    if (!flowId || flowId.length > 128) throw new Error('Launch flow ID is invalid')
    const flowKey = `${ownerId}:${flowId}`
    const sourceFingerprint = fingerprint(source)
    const existingId = this.flows.get(flowKey)
    if (existingId) {
      const existing = this.entries.get(existingId)
      if (!existing) throw new Error('Launch flow has expired')
      if (existing.sourceFingerprint !== sourceFingerprint) throw new Error('Launch flow context changed')
      return { entry: existing, joined: true }
    }
    const openForOwner = [...this.entries.values()].filter((entry) => entry.ownerId === ownerId && isUnsubmitted(entry.status)).length
    const openGlobal = [...this.entries.values()].filter((entry) => isUnsubmitted(entry.status)).length
    if (openForOwner >= MAX_PER_OWNER || openGlobal >= MAX_GLOBAL) throw new Error('Too many unsubmitted launch requests')
    const now = this.now()
    const entry: LaunchLedgerEntry<Session> = {
      requestId: randomUUID(), ownerId, flowId, sourceFingerprint, source,
      status: 'preparing', createdAt: now, updatedAt: now
    }
    this.entries.set(entry.requestId, entry)
    this.flows.set(flowKey, entry.requestId)
    return { entry, joined: false }
  }

  setPreparationPromise(entry: LaunchLedgerEntry<Session>, promise: Promise<AgentLaunchPreparation>): void {
    entry.preparationPromise = promise
    promise.then(
      (preparation) => {
        if (entry.status !== 'preparing') return
        entry.preparation = preparation
        entry.status = 'prepared'
        entry.updatedAt = this.now()
      },
      () => {
        if (entry.status === 'preparing') this.finish(entry, 'preProcessFailed')
      }
    )
  }

  requireOwned(requestId: string, ownerId: number): LaunchLedgerEntry<Session> {
    this.sweep()
    const entry = this.entries.get(requestId)
    if (!entry) throw new Error(`${LAUNCH_REQUEST_CLOSED}: unknown or expired launch request`)
    if (entry.ownerId !== ownerId) throw new Error('Launch request belongs to another window')
    return entry
  }

  reserveCommit(
    requestId: string,
    ownerId: number,
    payload: unknown
  ): { entry: LaunchLedgerEntry<Session>; joined?: Promise<AgentLaunchCommitResult<Session>>; stored?: AgentLaunchCommitResult<Session> } {
    const entry = this.requireOwned(requestId, ownerId)
    const commitFingerprint = fingerprint(payload)
    if (entry.commitFingerprint && entry.commitFingerprint !== commitFingerprint) {
      throw new Error('Launch request was already submitted with different choices')
    }
    if (entry.result) return { entry, stored: entry.result }
    if (entry.commitPromise) return { entry, joined: entry.commitPromise }
    if (entry.status !== 'prepared' || !entry.preparation) throw new Error(`${LAUNCH_REQUEST_CLOSED}: launch request is not ready to submit`)
    entry.commitFingerprint = commitFingerprint
    entry.status = 'pending'
    entry.updatedAt = this.now()
    return { entry }
  }

  setCommitPromise(entry: LaunchLedgerEntry<Session>, promise: Promise<AgentLaunchCommitResult<Session>>): void {
    entry.commitPromise = promise
    promise.then(
      (result) => {
        entry.result = result
        if (result.kind === 'created') entry.sessionId = getSessionId(result.session)
        this.finish(entry, result.kind === 'created' ? 'created' : 'preProcessFailed')
      },
      () => this.finish(entry, 'preProcessFailed')
    )
  }

  cancel(requestId: string, ownerId: number): boolean {
    const entry = this.requireOwned(requestId, ownerId)
    if (entry.status !== 'preparing' && entry.status !== 'prepared') return false
    this.finish(entry, 'cancelled')
    return true
  }

  cancelOwner(ownerId: number): string[] {
    const cancelled: string[] = []
    for (const entry of this.entries.values()) {
      if (entry.ownerId === ownerId && isUnsubmitted(entry.status)) {
        this.finish(entry, 'cancelled')
        cancelled.push(entry.requestId)
      }
    }
    return cancelled
  }

  result(requestId: string, ownerId: number): AgentLaunchRequestResult<Session> {
    let entry: LaunchLedgerEntry<Session>
    try {
      entry = this.requireOwned(requestId, ownerId)
    } catch {
      return { kind: 'unknown', launchRequestId: requestId }
    }
    if (entry.result) return entry.result
    if (entry.status === 'preProcessFailed') {
      return { kind: 'preProcessFailed', launchRequestId: requestId, code: 'PRE_PROCESS_FAILED', message: 'Launch failed before creating a process' }
    }
    return { kind: entry.status, launchRequestId: requestId } as AgentLaunchRequestResult<Session>
  }

  markSessionCreated(requestId: string, sessionId: string): void {
    const entry = this.entries.get(requestId)
    if (entry) entry.sessionId = sessionId
  }

  markSessionRemoved(sessionId: string): string[] {
    const removed: string[] = []
    for (const entry of this.entries.values()) {
      if (entry.sessionId === sessionId || (entry.result?.kind === 'created' && getSessionId(entry.result.session) === sessionId)) {
        entry.sessionRemovedAt = this.now()
        entry.updatedAt = this.now()
        removed.push(entry.requestId)
      }
    }
    return removed
  }

  private finish(entry: LaunchLedgerEntry<Session>, status: LedgerStatus): void {
    entry.status = status
    entry.updatedAt = this.now()
  }

  private sweep(): void {
    const now = this.now()
    for (const entry of this.entries.values()) {
      if (isUnsubmitted(entry.status) && now - entry.createdAt > PREPARE_TTL_MS) this.finish(entry, 'expired')
      const retainedCreatedSession = entry.status === 'created' && entry.sessionRemovedAt === undefined
      if (isTerminal(entry.status) && !retainedCreatedSession && now - entry.updatedAt > TOMBSTONE_TTL_MS) {
        this.entries.delete(entry.requestId)
        this.flows.delete(`${entry.ownerId}:${entry.flowId}`)
      }
    }
    const terminal = [...this.entries.values()]
      .filter((entry) => isTerminal(entry.status) && (entry.status !== 'created' || entry.sessionRemovedAt !== undefined))
      .sort((a, b) => a.updatedAt - b.updatedAt)
    while (terminal.length > MAX_TERMINAL) {
      const entry = terminal.shift()
      if (!entry) break
      this.entries.delete(entry.requestId)
      this.flows.delete(`${entry.ownerId}:${entry.flowId}`)
    }
  }
}

function isUnsubmitted(status: LedgerStatus): boolean {
  return status === 'preparing' || status === 'prepared'
}

function isTerminal(status: LedgerStatus): boolean {
  return status === 'created' || status === 'preProcessFailed' || status === 'cancelled' || status === 'expired'
}

function getSessionId(value: unknown): string | undefined {
  return value && typeof value === 'object' && typeof (value as { id?: unknown }).id === 'string'
    ? (value as { id: string }).id
    : undefined
}
