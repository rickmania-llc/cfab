import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { cx } from '../components/shared/classNames'
import { keepFocus } from '../components/shared/keepFocus'
import { useDialogFocus } from '../components/shared/useDialogFocus'

export interface PlainDialogProps {
  title: string
  className?: string
  /** Where closing is a choice of its own. */
  cancelLabel?: string
  isPending?: boolean
  onClose: () => void
  children: ReactNode
  /** The buttons beside `Cancel`. */
  actions?: ReactNode
}

const STOPS = 'input:not(:disabled), select:not(:disabled), textarea:not(:disabled), button:not(:disabled)'

/** A dialog that keeps the focus and gives it back. */
export function PlainDialog({ title, className, cancelLabel = 'Cancel', isPending = false, onClose, children, actions }: PlainDialogProps) {
  const dialog = useRef<HTMLDivElement>(null)
  // A field with autofocus has the focus before any effect runs.
  const [before] = useState(() => (document.activeElement instanceof HTMLElement ? document.activeElement : null))
  useDialogFocus(dialog)
  useEffect(() => {
    // The item of a menu is gone by now, and the menu has given the focus back to its button.
    const active = document.activeElement
    const back = before?.isConnected || !(active instanceof HTMLElement) ? before : active
    if (!dialog.current?.contains(document.activeElement)) dialog.current?.querySelector<HTMLElement>(STOPS)?.focus()
    return () => back?.focus()
  }, [before])

  function handleKeyDown(event: KeyboardEvent): void {
    event.stopPropagation()
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape' && !isPending) onClose()
    if (event.key !== 'Tab') return
    const stops = [...(dialog.current?.querySelectorAll<HTMLElement>(STOPS) ?? [])]
    const at = stops.indexOf(document.activeElement as HTMLElement)
    const next = event.shiftKey ? Math.max(at, 0) - 1 : at + 1
    event.preventDefault()
    stops.at(next % stops.length)?.focus()
  }

  return (
    <div className="cfab-dialog-overlay" data-cfab-modal-active="true" onMouseDown={keepFocus} onClick={(event) => event.stopPropagation()}>
      <div ref={dialog} className={cx('cfab-dialog', className)} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} onKeyDown={handleKeyDown}>
        <div className="cfab-dialog__header"><h2 className="cfab-dialog__title">{title}</h2></div>
        <div className="cfab-dialog__body">
          {children}
          <div className="cfab-dialog__actions">
            <button type="button" className="cfab-dialog__btn cfab-dialog__btn--cancel" disabled={isPending} onClick={onClose}>{cancelLabel}</button>
            {actions}
          </div>
        </div>
      </div>
    </div>
  )
}
