// A modal confirmation that traps focus. The caller runs the action and passes its pending state.
import { useEffect, useRef, type ReactNode } from 'react'
import { AlertTriangle, Loader2, X } from 'lucide-react'
import { cx } from './classNames'
import { keepFocus } from './keepFocus'
import { useDialogFocus } from './useDialogFocus'

export interface ConfirmDialogProps {
  title: string
  message: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  isOpen: boolean
  /** The dialog never awaits `onConfirm`; the caller says when the action is running. */
  isPending: boolean
  variant?: 'destructive' | 'default'
  /** A further button between the two. */
  other?: { label: string; onClick: () => void }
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
  other,
  onConfirm,
  onClose
}: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null)
  const previouslyFocusedRef = useRef<HTMLElement | null>(null)
  useDialogFocus(dialogRef)

  // Escape is ignored while the action is pending.
  useEffect(() => {
    if (!isOpen) return
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape' && !isPending) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, isPending, onClose])

  // Focus moves into the dialog, Tab cycles inside it, and closing returns focus to the trigger.
  useEffect(() => {
    if (!isOpen) return
    previouslyFocusedRef.current = document.activeElement as HTMLElement | null
    const initialFocusable = dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
    initialFocusable?.[0]?.focus()

    function handleTab(event: KeyboardEvent): void {
      if (event.key !== 'Tab' || !dialogRef.current) return
      const focusable = Array.from(dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
      if (focusable.length === 0) return event.preventDefault()
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.current)) {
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
    <div className="cfab-dialog-overlay" onMouseDown={keepFocus}>
      <div ref={dialogRef} className="cfab-dialog" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}>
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
            {other && (
              <button type="button" onClick={other.onClick} disabled={isPending} className="cfab-dialog__btn cfab-dialog__btn--secondary">{other.label}</button>
            )}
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
