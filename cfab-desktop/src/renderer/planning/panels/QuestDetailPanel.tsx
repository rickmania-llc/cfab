// QuestDetailPanel (RD d11-planning-panels R5/R8) -- the Dockview panel-
// host wrapper registered at `quest-detail`, replacing D:7's placeholder
// stub. `params.epic`/`params.quest` are identity-only (D:7 rule);
// `params.tab`/`params.selectedShard` are the panel-local view state (OQ9
// Decision 1), and the Dockview params ARE the single source of truth for
// them: every local change writes straight through `api.updateParameters`
// (merge semantics), dockview-react force-re-renders this component with
// the merged params (ReactComponentBridge.update), and the same params
// serialize into the layout so the view restores on
// reopen/perspective-restore.
//
// Web-parity containment: `openEntity` re-points an ALREADY-OPEN quest
// panel at a shard/grail view the same way -- `openDocument`'s `navigate`
// merges the tab/selection params in from outside; because there is no
// local state shadowing the params, that inbound write and a local click
// are literally the same code path.
import type { IDockviewPanelProps } from 'dockview-react'
import type { QuestDetailPanelParams } from '../../workbench/openEntity'
import { openEntity } from '../../workbench/openEntity'
import { QuestDetail } from '../QuestDetail'

export function QuestDetailPanel({ api, params }: IDockviewPanelProps<QuestDetailPanelParams>) {
  return (
    <QuestDetail
      epicSlug={params.epic}
      questSlug={params.quest}
      tab={params.tab ?? 'goal'}
      onTabChange={(tab) => api.updateParameters({ tab })}
      selectedShard={params.selectedShard ?? null}
      onSelectedShardChange={(shard) => api.updateParameters({ selectedShard: shard })}
      onOpenEntity={openEntity}
    />
  )
}

export default QuestDetailPanel
