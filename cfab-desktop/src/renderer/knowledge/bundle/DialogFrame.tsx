import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export interface DialogFrameProps {
  title: string
  busy: boolean
  wide?: boolean
  onClose: () => void
  children: ReactNode
  actions: ReactNode
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/** The shared overlay, Escape-to-close and focus trap of the bundle dialogs, styled like ConfirmDialog. */
export function DialogFrame({ title, busy, wide, onClose, children, actions }: DialogFrameProps) {
  const dialogRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function onKey(event: KeyboardEvent): void {
      if (event.key === 'Escape' && !busy) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [busy, onClose])

  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    dialogRef.current?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR)?.focus()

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
      previouslyFocused?.focus?.()
    }
  }, [])

  return (
    <div className="cfab-dialog-overlay">
      <div
        ref={dialogRef}
        className={wide ? 'cfab-dialog cfab-bundle-dialog cfab-bundle-dialog--wide' : 'cfab-dialog cfab-bundle-dialog'}
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <div className="cfab-dialog__header">
          <div className="cfab-dialog__title-row">
            <h2 className="cfab-dialog__title">{title}</h2>
          </div>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="cfab-dialog__close">
            <X size={16} />
          </button>
        </div>
        <div className="cfab-dialog__body">
          <div className="cfab-bundle-dialog__content">{children}</div>
          <div className="cfab-dialog__actions">{actions}</div>
        </div>
      </div>
    </div>
  )
}
