// The Sessions panel. It acts at once through the CLI and has no part in the dialog's Save.
import { useEffect, useId, useMemo, useState } from 'react'
import { isOver } from '../../../shared/bots/crew'
import { SessionSwitch, switchTable, type LineQuestion } from '../../../shared/bots/sessionSwitch'
import { useSessions } from '../../bots/botsStore'
import { cx } from '../../components/shared/classNames'
import type { SettingsSectionContext } from './sectionRegistry'

export function SessionsSection({ goToSection }: SettingsSectionContext) {
  const [view, setView] = useState<SessionSwitch['view'] | null>(null)
  const control = useMemo(() => new SessionSwitch(window.cfab.sessionSetup, setView), [])
  useEffect(() => void control.load(), [control])
  const held = useSessions().filter((session) => session.hold === 'helper' && !isOver(session)).length
  const labelId = useId()
  const setup = view?.setup ?? null
  const isBusy = view?.isBusy ?? true
  const { isOn, canMove, canTurnOff, rows } = switchTable(setup, held)

  return (
    <div className="cfab-settings-dialog__section">
      <div className="cfab-sessions-switch">
        <div>
          <h3 id={labelId} className="cfab-sessions-switch__title">Keep sessions running</h3>
          <p className="cfab-settings-dialog__help">
            Claude Code and Antigravity sessions go on when their window closes, and you can open them from any terminal
            or from this app.
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={isOn}
          aria-labelledby={labelId}
          disabled={!canMove || isBusy}
          className={cx('cfab-sessions-switch__toggle', isOn && 'cfab-sessions-switch__toggle--on')}
          onClick={() => void control.move()}
        >
          <span className="cfab-sessions-switch__knob" />
        </button>
      </div>

      {view?.error && <p className="cfab-settings-dialog__warning" role="alert">{view.error}</p>}
      {view?.question && <Question question={view.question} onAnswer={(isYes) => void control.answer(isYes)} />}
      {!view?.question && rows.length > 0 && (
        <dl className="cfab-sessions-rows">
          {rows.map(({ name, text }) => (
            <div key={name} className="cfab-sessions-rows__row">
              <dt>{name}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
      )}
      {!view?.question && canTurnOff && (
        <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" disabled={isBusy} onClick={() => void control.turnOff()}>
          Turn off in this app too
        </button>
      )}
      {setup && !setup.isSetUp && (
        <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" onClick={() => goToSection('about')}>
          Set up in About
        </button>
      )}

      {setup && (
        <label className="cfab-settings-dialog__field">
          <span className="cfab-settings-dialog__label">Shortcut to leave a session in a terminal</span>
          <select value={setup.leaveKey} disabled={isBusy} onChange={(event) => void control.setLeaveKey(event.target.value)}>
            {setup.leaveKeys.map((key) => <option key={key} value={key}>{key}</option>)}
          </select>
          <span className="cfab-settings-dialog__help">The session keeps running. Terminals opened from now on use it.</span>
        </label>
      )}
      <p className="cfab-settings-dialog__help">
        This is the same switch as <code>cfab sessions on</code> and <code>cfab sessions off</code> in a terminal.
      </p>
    </div>
  )
}

function Question({ question, onAnswer }: { question: LineQuestion; onAnswer: (isYes: boolean) => void }) {
  return (
    <div className="cfab-sessions-question" role="group" aria-label={question.title}>
      <h4 className="cfab-sessions-question__title">{question.title}</h4>
      <p className="cfab-settings-dialog__help">
        Your terminals need them to start sessions this way. Nothing else in the file changes, and you can take them out
        again.
      </p>
      <pre className="cfab-sessions-question__lines">{question.lines.join('\n')}</pre>
      <div className="cfab-sessions-question__answers">
        <button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" onClick={() => onAnswer(true)}>Add and turn on</button>
        <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" onClick={() => onAnswer(false)}>Not now</button>
      </div>
    </div>
  )
}

export default SessionsSection
