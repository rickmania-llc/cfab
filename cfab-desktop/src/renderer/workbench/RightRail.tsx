// The permanent right rail, the same in every section: the activity panel's button, a face for each bot, the shells, and "+".
import { useMemo, type FC } from 'react'
import { Activity } from 'lucide-react'
import { stripLabel } from '../../shared/bots/botText'
import { isBot, strip } from '../../shared/bots/crew'
import { BotFace } from '../bots/BotFace'
import { useSessions } from '../bots/botsStore'
import { openBot, WORKBENCH } from '../bots/openBot'
import { SendBotMenu } from '../bots/SendBotMenu'
import { tooltipOf } from '../bots/tooltip'
import { useBotMenu } from '../bots/useBotMenu'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { useTerminalStore } from '../terminal/terminalStore'
import { useWorkbenchStore } from './workbenchStore'
import './chrome.css'

export const RightRail: FC = () => {
  const activityExpanded = useWorkbenchStore((state) => state.activityExpanded)
  const setActivityExpanded = useWorkbenchStore((state) => state.setActivityExpanded)
  const sessions = useSessions()
  const shown = useMemo(() => strip(sessions), [sessions])
  const inDrawer = useTerminalStore((state) => (state.drawerOpen ? state.activeSessionId : null))
  const menu = useBotMenu(WORKBENCH)
  const send = useOpenTerminal()
  const ShellIcon = AGENT_TYPE_ICONS.shell

  return (
    <div className="cfab-right-rail">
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
        {shown.map((session) => (
          <button
            key={session.id}
            type="button"
            title={isBot(session) ? tooltipOf(session) : session.name}
            aria-label={isBot(session) ? stripLabel(session) : session.name}
            aria-pressed={session.id === inDrawer}
            className={
              'cfab-right-rail__button cfab-right-rail__bot' +
              (session.id === inDrawer ? ' cfab-right-rail__button--active' : '') +
              (!isBot(session) && session.state === 'exited' ? ' cfab-right-rail__bot--exited' : '')
            }
            onClick={() => openBot(session.id)}
            onContextMenu={(event) => isBot(session) && menu.openMenu(event, session)}
          >
            {isBot(session)
              ? <BotFace job={session.job} look={session.look} need={session.need} size={30} isHidden />
              : <ShellIcon size={18} aria-hidden="true" />}
          </button>
        ))}
      </div>
      <SendBotMenu onSend={send} buttonClass="cfab-right-rail__button" />
      {menu.layer}
    </div>
  )
}

export default RightRail
