import { ListChecks } from 'lucide-react'
import { tabNotice } from '../../shared/backlog/backlogText'
import { isFill, type BacklogRow } from '../../shared/backlogShapes'
import { CardSkeleton, EmptyState } from '../components/shared'
import { CompareResult } from './CompareResult'
import { FirstFill } from './FirstFill'
import { useProposal } from './useBacklog'
import type { ProposalBots } from './useProposals'

export interface ProposalPageProps {
  project: string
  root: string | null
  id: string
  rows: readonly BacklogRow[]
  now: Date
  discard: ProposalBots['discard']
  onBack: () => void
  onOpenItem: (item: string) => void
}

export function ProposalPage({ project, root, id, rows, now, discard, onBack, onOpenItem }: ProposalPageProps) {
  const { read, data, refetch } = useProposal(project, id)
  if (!data) {
    if (!read) return <CardSkeleton count={3} />
    return (
      <EmptyState
        icon={ListChecks} message={read.state === 'not_found' ? 'It is not there any more' : 'It cannot be read'} hint={tabNotice(read) ?? undefined}
        action={<button type="button" className="cfab-backlog-btn" onClick={onBack}>Back to the backlog of {project}</button>}
      />
    )
  }
  const shared = { project, readAgain: refetch, onBack, discard: () => discard(id) }
  return isFill(data) ? <FirstFill {...shared} proposal={data} /> : <CompareResult {...shared} root={root} proposal={data} rows={rows} now={now} onOpenItem={onOpenItem} />
}
