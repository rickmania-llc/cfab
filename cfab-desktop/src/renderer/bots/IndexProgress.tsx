import type { SessionInfo } from '../../shared/ipc'
import { NOTHING_YET, indexParts } from '../../shared/bots/desk'
import { useIndexShown } from './crewData'

/** How far the index of a project is, and what stopped it. */
export function IndexProgress({ bot }: { bot: SessionInfo }) {
  useIndexShown(bot)
  const { bar, counts, finished, failure } = indexParts(bot.index)
  if (!bar && counts.length === 0 && !failure) return <p className="cfab-desk__nothing">{NOTHING_YET.progress}</p>
  return (
    <div className="cfab-desk__text">
      {bar && <progress className="cfab-index-bar" max={bar.max} value={bar.value} aria-label="Folders mapped" />}
      {failure && <p className="cfab-dialog__error" role="alert">{failure}</p>}
      <dl className="cfab-index-counts">
        {counts.map(({ name, text }) => <div key={name}><dt>{name}</dt><dd>{text}</dd></div>)}
        {finished.length > 0 && <div><dt>Finished</dt><dd>{finished.join(', ')}</dd></div>}
      </dl>
    </div>
  )
}
