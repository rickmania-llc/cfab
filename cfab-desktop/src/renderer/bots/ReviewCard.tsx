import type { RunToReview } from '../../shared/ipc'
import { isAtRest } from '../../shared/bots/botStatus'
import { JOB_NAMES, testResultText } from '../../shared/bots/botText'
import { toastCliError } from '../components/shared'
import { toCliToast } from '../cliError'
import { useKnownRuns } from '../factory/knownRuns'
import { useFeature } from '../planning/hooks/usePlanning'
import { openEntity } from '../workbench/openEntity'
import { BotFace } from './BotFace'
import { useSession } from './botsStore'
import { useSendBot } from './useSendBot'

/** A finished run under `Needs you`. */
export function ReviewCard({ review: { epic, feature: slug, name, runId, testStatus, bot: botId } }: { review: RunToReview }) {
  const bot = useSession(botId)
  const { data } = useFeature(epic, slug)
  const runs = useKnownRuns()
  const send = useSendBot()
  const feature = data?.slug === slug ? data : undefined
  const result = testResultText(testStatus)

  function sendReviewer(): void {
    if (!feature || !runs) return
    const from = bot && isAtRest(bot) ? bot : undefined
    void send({ step: { job: 'review', runId, blocked: null }, facts: { epic, feature, runs }, on: name, from })
      .catch((error: unknown) => toastCliError(toCliToast(error)))
  }

  return (
    <article className="cfab-crew-card cfab-crew-card--needs-you" aria-label={`${name}: its run waits for a review`}>
      <span className="cfab-crew-card__face"><BotFace job="factory" look={bot?.look ?? 'ended'} need={bot?.need ?? null} size={68} /></span>
      <div className="cfab-crew-card__body">
        <header className="cfab-crew-card__head"><h3 className="cfab-crew-card__name">{bot?.name ?? JOB_NAMES.factory}</h3></header>
        <button type="button" className="cfab-crew-link" onClick={() => openEntity({ entityType: 'feature', ref: { epic, feature: slug } })}>{name}</button>
        <p className="cfab-crew-card__headline">Its run is finished and waits for a review.</p>
        {result && <p className="cfab-crew-card__line">{result}</p>}
        <div className="cfab-crew-card__actions">
          <button type="button" className="cfab-crew-button cfab-crew-button--needs-you" disabled={!feature || !runs} onClick={sendReviewer}>Send a reviewer</button>
          <button type="button" className="cfab-crew-button" onClick={() => void window.cfab.bots.dismissRun(runId).catch((error: unknown) => toastCliError(toCliToast(error)))}>Dismiss</button>
        </div>
      </div>
    </article>
  )
}
