import type { ReactNode } from 'react'
import { ListChecks } from 'lucide-react'
import { EmptyState } from '../components/shared'

/** A backlog that never had an item. */
export function EmptyBacklog({ children }: { children: ReactNode }) {
  return <EmptyState icon={ListChecks} message="No items yet" action={<span className="cfab-backlog-empty__acts">{children}</span>} />
}
