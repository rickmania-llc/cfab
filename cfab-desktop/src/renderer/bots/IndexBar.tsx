import type { SessionInfo } from '../../shared/ipc'
import { useIndexShown } from './crewData'

/** How much of the project an index bot has mapped. */
export function IndexBar({ bot }: { bot: SessionInfo }) {
  useIndexShown(bot)
  const { index } = bot
  if (!index?.total) return null
  const { mapped, total } = index
  return <progress className="cfab-index-bar" max={total} value={Math.min(mapped, total)} aria-label="Folders mapped" />
}
