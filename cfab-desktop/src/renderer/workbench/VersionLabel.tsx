// The status bar's version label: v<version> for a packaged app, dev otherwise. Opens Settings at About.
import { useSystemInfo } from '../hooks/useSystemInfo'
import { useWorkbenchStore } from './workbenchStore'

export function VersionLabel() {
  const info = useSystemInfo()
  const openSettings = useWorkbenchStore((state) => state.openSettings)
  if (!info) return null
  const label = info.product.packaged ? `v${info.product.version}` : 'dev'
  const attention = info.attention.length > 0
  return (
    <button
      type="button"
      onClick={() => openSettings('about')}
      title={attention ? `${label}: ${info.attention.join(' ')}` : `${label}: open About`}
      aria-label={`Version ${label}${attention ? ', needs attention' : ''}; open About`}
      style={{
        background: 'transparent',
        border: 'none',
        color: 'inherit',
        cursor: 'pointer',
        display: 'flex',
        alignItems: 'center',
        gap: 4
      }}
    >
      {label}
      {attention && (
        <span
          aria-hidden="true"
          style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--cfab-status-warning)' }}
        />
      )}
    </button>
  )
}

export default VersionLabel
