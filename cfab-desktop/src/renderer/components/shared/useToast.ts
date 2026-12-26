// The imperative toast(...) API + its Zustand-backed store (RD
// d8-shared-primitives R8, catalog 2.7). Any component calls `toast(...)`
// (or the `toastCliError`/`toastWatcherWarning` convenience wrappers) to
// raise a toast without prop-drilling; `ToastLayer.tsx` (mounted once near
// the app root, a D:2/D:7 host concern) subscribes to `useToastStore` and
// renders the stack. Zustand for the store, matching this app's own
// established client-state convention (`workbench/workbenchStore.ts`).
import { create } from 'zustand'
import type { CliErrorDetails } from '../../../shared/types/cli'
import type { WatcherHealth } from '../../../shared/types/topics'

export type ToastVariant = 'info' | 'success' | 'error' | 'warning'

export interface ToastInput {
  message: string
  variant?: ToastVariant
  /** The structured payload behind the ToastLayer's "Details" expander -- omitted entirely renders no expander (a plain-string toast degrades gracefully, R8 acceptance). */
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

/**
 * The renderer surface for D:5's typed results (R8; D:5 states D:8 owns
 * presentation): renders a real `CliResult` `ok:false` envelope human-
 * readably -- `message` always, `details` behind the ToastLayer's expander.
 * Degrades gracefully against a plain (non-`CliResult`) failure shape too.
 */
export function toastCliError(result: { message?: string; details?: CliErrorDetails }): string {
  return toast({ message: result.message ?? 'Command failed', details: result.details, variant: 'error' })
}

/** A CLI action's success toast (e.g. "Quest archived — payment-research"). */
export function toastCliSuccess(message: string): string {
  return toast({ message, variant: 'success' })
}

/** A D:4 watcher-health degradation -> a warning toast (handoff §8 Resilience), complementing the D:7 status-bar WatcherHealth slot. */
export function toastWatcherWarning(status: { health: WatcherHealth; message?: string }): string {
  return toast({ message: status.message ?? `Watcher ${status.health}`, variant: 'warning' })
}
