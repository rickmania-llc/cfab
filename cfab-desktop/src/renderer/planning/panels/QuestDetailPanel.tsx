// `tab` and `selectedShard` live only in the Dockview params, so a local click and an `openEntity` ref from outside
// are the same write, and the view restores on reopen.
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
