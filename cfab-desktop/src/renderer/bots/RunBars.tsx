import type { BotRun } from '../../shared/ipc'
import { phaseWord } from '../../shared/bots/botText'
import { barColour } from '../../shared/runSteps'
import { cx } from '../components/shared/classNames'

const isPresent = (tone: string): boolean => tone === 'active' || tone === 'waiting' || tone === 'error'

/** The steps of a bot's factory run, each a bar in the colour of its state. */
export function RunBars({ run }: { run: BotRun }) {
  return (
    <ol className="cfab-run-bars">
      {run.steps.map(({ key, tone, note }) => (
        <li key={key} className="cfab-run-bars__step" title={note} aria-current={isPresent(tone) ? 'step' : undefined}>
          <span className={`cfab-run-bars__bar cfab-run-bars__bar--${barColour(tone)}`} />
          <span className={cx('cfab-run-bars__word', isPresent(tone) && 'cfab-run-bars__word--present')}>{phaseWord(key)}</span>
        </li>
      ))}
    </ol>
  )
}
