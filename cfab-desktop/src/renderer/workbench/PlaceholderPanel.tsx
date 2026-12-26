// The registry's shared placeholder stub (RD d7-workbench-shell R2,
// explicit requirement): every panel-type name in `panelRegistry.ts` maps
// to this ONE component. It renders a neutral empty/loading state and
// reads only its `params` identity (never live data -- `params` =
// identity, store = truth, D4) so a restored perspective (R5/R6) has
// something real to show before the owning feature (D:9-D:15) replaces
// this stub at the same registry name. Kept in its own file (rather than
// alongside the registry's non-component exports) so this module exports
// nothing but the one component.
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
