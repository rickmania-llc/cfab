// ConfirmDialog (RD d8-shared-primitives R7, catalog 2.6). Ported from
// `components/ui/ConfirmDialog.tsx` (re-implemented, never imported) --
// verbatim prop contract (`message`/`onClose`, not `body`/`onCancel`;
// `isPending` already controlled by the caller, not awaited internally --
// the dialog owns the pending UX, D:5 owns the subprocess). Extended
// minimally per R7:
//   1. The port's `'Working…'` TEXT SWAP on the confirm button is replaced
//      by a spinner (an `aria-label` keeps the same information available
//      to assistive tech).
//   2. A focus-trap is ADDED (absent from the port): Tab/Shift-Tab cycles
//      within the dialog, focus moves to the dialog on open, and returns to
//      the trigger on close.
//   3. The port's Escape-closes `useEffect` is guarded to fire only when
//      NOT pending.
//
// No `cli.mutate` call lives in this file (Resolved Decision #5) -- the
// consumer wires `onConfirm` to its own `cli.mutate(...)` call and drives
// `isPending` from that promise's lifecycle.
import { useEffect, useRef, type ReactNode } from 'react'
import { AlertTriangle, Loader2, X } from 'lucide-react'
import { cx } from './classNames'

export interface ConfirmDialogProps {
  title: string
  message: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  isOpen: boolean
  /** Caller-driven pending state (R7 Notes) -- typically the caller's own `cli.mutate(...)` promise lifecycle. This dialog never awaits a promise itself. */
  isPending: boolean
  variant?: 'destructive' | 'default'
  onConfirm: () => void
  onClose: () => void
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

export function ConfirmDialog({
  title,
  message,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  isOpen,
  isPending,
  variant = 'destructive',
  onConfirm,
  onClose
}: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const previouslyFocusedRef = useRef<HTMLElement | null>(null)

  // Escape closes -- guarded to fire only when NOT pending (R7 MOD over the
  // port, which closed unconditionally on Escape).
  useEffect(() => {
    if (!isOpen) return
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape' && !isPending) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, isPending, onClose])

  // Focus-trap (R7 MOD -- absent from the port): capture the trigger on
  // open, focus the dialog's first focusable element, cycle Tab/Shift+Tab
  // within the dialog while open, and restore focus to the trigger on
  // close/unmount.
  useEffect(() => {
    if (!isOpen) return
    previouslyFocusedRef.current = document.activeElement as HTMLElement | null
    const initialFocusable = dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
    initialFocusable?.[0]?.focus()

    function handleTab(event: KeyboardEvent): void {
      if (event.key !== 'Tab' || !dialogRef.current) return
      const focusable = Array.from(dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
      if (focusable.length === 0) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    window.addEventListener('keydown', handleTab)
    return () => {
      window.removeEventListener('keydown', handleTab)
      previouslyFocusedRef.current?.focus?.()
    }
  }, [isOpen])

  if (!isOpen) return null

  const isDestructive = variant === 'destructive'

  return (
    <div className="cfab-dialog-overlay">
      <div ref={dialogRef} className="cfab-dialog" role="dialog" aria-modal="true" aria-label={title}>
        <div className="cfab-dialog__header">
          <div className="cfab-dialog__title-row">
            {isDestructive && (
              <AlertTriangle size={16} className="cfab-dialog__title-icon" aria-hidden="true" />
            )}
            <h2 className="cfab-dialog__title">{title}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isPending}
            aria-label="Close"
            className="cfab-dialog__close"
          >
            <X size={16} />
          </button>
        </div>

        <div className="cfab-dialog__body">
          <div className="cfab-dialog__message">{message}</div>
          <div className="cfab-dialog__actions">
            <button
              type="button"
              onClick={onClose}
              disabled={isPending}
              className="cfab-dialog__btn cfab-dialog__btn--cancel"
            >
              {cancelLabel}
            </button>
            <button
              type="button"
              onClick={onConfirm}
              disabled={isPending}
              aria-label={isPending ? 'Working…' : undefined}
              className={cx(
                'cfab-dialog__btn',
                isDestructive ? 'cfab-dialog__btn--destructive' : 'cfab-dialog__btn--primary'
              )}
            >
              {isPending ? <Loader2 size={14} className="cfab-spin" aria-hidden="true" /> : confirmLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

export default ConfirmDialog
