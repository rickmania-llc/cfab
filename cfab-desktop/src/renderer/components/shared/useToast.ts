// The imperative toast API and its store: any component raises a toast, and the one `ToastLayer` renders the stack.
import { create } from 'zustand'
import type { CliErrorDetails } from '../../../shared/types/cli'
import type { WatcherHealth } from '../../../shared/types/topics'

export type ToastVariant = 'info' | 'success' | 'error' | 'warning'

export interface ToastInput {
  message: string
  variant?: ToastVariant
  /** Shown behind the toast's "Details" expander; without it there is no expander. */
  details?: CliErrorDetails
  /** Auto-dismiss delay in ms; `0` disables auto-dismiss (manual-dismiss only). */
  durationMs?: number
}

export interface ToastRecord {
  id: string
  message: string
  variant: ToastVariant
  details?: CliErrorDetails
  durationMs: number
}

interface ToastStoreState {
  toasts: ToastRecord[]
  push: (input: string | ToastInput) => string
  dismiss: (id: string) => void
}

const DEFAULT_DURATION_MS = 6000

let nextToastId = 0

export const useToastStore = create<ToastStoreState>((set) => ({
  toasts: [],
  push: (input) => {
    const normalized: ToastInput = typeof input === 'string' ? { message: input } : input
    nextToastId += 1
    const id = `toast-${nextToastId}`
    const record: ToastRecord = {
      id,
      message: normalized.message,
      variant: normalized.variant ?? 'info',
      details: normalized.details,
      durationMs: normalized.durationMs ?? DEFAULT_DURATION_MS
    }
    set((state) => ({ toasts: [...state.toasts, record] }))
    return id
  },
  dismiss: (id) => set((state) => ({ toasts: state.toasts.filter((toast) => toast.id !== id) }))
}))

/** Raises a toast; returns its id (for an early manual `dismissToast` call). */
export function toast(input: string | ToastInput): string {
  return useToastStore.getState().push(input)
}

export function dismissToast(id: string): void {
  useToastStore.getState().dismiss(id)
}

/** A failed command as a toast: the message, with any details behind the expander. */
export function toastCliError(result: { message?: string; details?: CliErrorDetails }): string {
  return toast({ message: result.message ?? 'Command failed', details: result.details, variant: 'error' })
}

/** A CLI action's success toast (e.g. "Quest archived — payment-research"). */
export function toastCliSuccess(message: string): string {
  return toast({ message, variant: 'success' })
}

/** Warns that the file watcher is degraded. */
export function toastWatcherWarning(status: { health: WatcherHealth; message?: string }): string {
  return toast({ message: status.message ?? `Watcher ${status.health}`, variant: 'warning' })
}
