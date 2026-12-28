// The permanent right rail, the same in every section: the activity panel's button, a face for each bot, the shells, and "+".
import { useRef, type FC } from 'react'
import { Activity } from 'lucide-react'
import { stripLabel, windowWords } from '../../shared/bots/botText'
import { isBot, stripMark } from '../../shared/bots/crew'
import type { SessionInfo } from '../../shared/ipc'
import { BotFace } from '../bots/BotFace'
import { clickFace, WORKBENCH } from '../bots/openBot'
import { useOpenBotStore } from '../bots/openBotStore'
import { SendBotMenu } from '../bots/SendBotMenu'
import { tooltipOf } from '../bots/tooltip'
import { useBotMenu } from '../bots/useBotMenu'
import { useStrip } from '../bots/useStrip'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { useWorkbenchStore } from './workbenchStore'
import './chrome.css'

export const RightRail: FC = () => {
  const activityExpanded = useWorkbenchStore((state) => state.activityExpanded)
  const setActivityExpanded = useWorkbenchStore((state) => state.setActivityExpanded)
  const bar = useRef<HTMLDivElement>(null)
  const openId = useOpenBotStore((state) => state.id)
  const menu = useBotMenu(WORKBENCH)
  const { groups, handlers } = useStrip(bar, menu.isMenuOpen)
  const send = useOpenTerminal()
  const ShellIcon = AGENT_TYPE_ICONS.shell

  function face(session: SessionInfo) {
    const mark = stripMark(session, openId)
    return (
      <button
        key={session.id}
        type="button"
        title={(isBot(session) ? tooltipOf(session) : session.name) + windowWords(session)}
        aria-label={stripLabel(session)}
        aria-pressed={mark === 'here'}
        className={
          'cfab-right-rail__button cfab-right-rail__bot' +
          (mark === 'here' ? ' cfab-right-rail__button--active cfab-right-rail__bot--here' : '') +
          (mark === 'elsewhere' ? ' cfab-right-rail__bot--elsewhere' : '') +
          (!isBot(session) && session.state === 'exited' ? ' cfab-right-rail__bot--exited' : '')
        }
        onClick={() => clickFace(session.id)}
        onContextMenu={(event) => isBot(session) && menu.openMenu(event, session)}
      >
        {isBot(session)
          ? <BotFace job={session.job} look={session.look} need={session.need} size={30} isHidden />
          : <ShellIcon size={18} aria-hidden="true" />}
      </button>
    )
  }

  return (
    <>
      <div ref={bar} className="cfab-right-rail" {...handlers}>
        <button
          type="button"
          title="Activity"
          aria-label="Toggle the activity panel"
          aria-pressed={activityExpanded}
          className={'cfab-right-rail__button' + (activityExpanded ? ' cfab-right-rail__button--active' : '')}
          onClick={() => setActivityExpanded(!activityExpanded)}
        >
          <Activity size={18} />
        </button>
        <div className="cfab-right-rail__rule" />
        <div className="cfab-right-rail__strip">
          {/* All in one row of children: a face that goes to another group stays the same button and keeps its focus. */}
          {groups.flatMap(({ key, sessions }, index) => [
            index > 0 && <div key={`above ${key}`} className="cfab-right-rail__line" />,
            ...sessions.map(face)
          ])}
        </div>
        <SendBotMenu onSend={send} buttonClass="cfab-right-rail__button" />
      </div>
      {menu.layer}
    </>
  )
}

export default RightRail
