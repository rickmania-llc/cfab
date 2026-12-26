// ToastLayer (RD d8-shared-primitives R8, catalog 2.7; NEW -- no direct
// port). A bottom-right transient stack: CLI action results, CLI errors
// (rendered human-readably from D:5's structured payload with a Details
// expander -- never a raw JSON dump), and watcher warnings. Mounts ONCE
// near the app root (a D:2/D:7 host concern for placement); any component
// raises a toast via the `toast(...)` API in `useToast.ts` without prop-
// drilling.
import { useEffect } from 'react'
import { AlertTriangle, CheckCircle, Info, X, type LucideIcon } from 'lucide-react'
import { dismissToast, useToastStore, type ToastRecord, type ToastVariant } from './useToast'
import { cx } from './classNames'

const VARIANT_ICON: Record<ToastVariant, LucideIcon> = {
  info: Info,
  success: CheckCircle,
  warning: AlertTriangle,
  error: AlertTriangle
}

function ToastItem({ record }: { record: ToastRecord }) {
  // Auto-dismiss (with the manual dismiss button below always available) --
  // `durationMs: 0` opts a toast out of auto-dismiss entirely.
  useEffect(() => {
    if (record.durationMs <= 0) return
    const timer = window.setTimeout(() => dismissToast(record.id), record.durationMs)
    return () => window.clearTimeout(timer)
  }, [record.id, record.durationMs])

  const Icon = VARIANT_ICON[record.variant]

  return (
    <div className={cx('cfab-toast', `cfab-toast--${record.variant}`)}>
      <Icon size={16} className="cfab-toast__icon" aria-hidden="true" />
      <div className="cfab-toast__body">
        <p className="cfab-toast__message">{record.message}</p>
        {record.details && (
          <details className="cfab-toast__details">
            <summary>Details</summary>
            <pre className="cfab-toast__details-pre">{JSON.stringify(record.details, null, 2)}</pre>
          </details>
        )}
      </div>
      <button
        type="button"
        className="cfab-toast__dismiss"
        aria-label="Dismiss notification"
        onClick={() => dismissToast(record.id)}
      >
        <X size={14} />
      </button>
    </div>
  )
}

export function ToastLayer() {
  const toasts = useToastStore((state) => state.toasts)

  return (
    <div className="cfab-toast-stack" role="region" aria-label="Notifications" aria-live="polite">
      {toasts.map((record) => (
        <ToastItem key={record.id} record={record} />
      ))}
    </div>
  )
}

export default ToastLayer
