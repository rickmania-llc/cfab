// The panel registry's default entry, for a name with no component of its own.
import type { FC } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'

export const PlaceholderPanel: FC<IDockviewPanelProps> = ({ api, params }) => {
  const identity = params && Object.keys(params).length > 0 ? JSON.stringify(params) : null
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 4,
        height: '100%',
        alignItems: 'center',
        justifyContent: 'center',
        color: 'var(--cfab-foreground)',
        textAlign: 'center',
        padding: 16
      }}
    >
      <p style={{ opacity: 0.85 }}>{api.component} -- not yet available</p>
      {identity && <p style={{ opacity: 0.5, fontSize: '0.75rem', wordBreak: 'break-all' }}>{identity}</p>}
    </div>
  )
}

export default PlaceholderPanel
