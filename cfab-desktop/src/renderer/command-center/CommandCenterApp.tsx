// The Wall in a window of its own: a plain React tree, with no dock, over the workbench's main-process services.
import { useState } from 'react'
import { countsText } from '../../shared/bots/botText'
import { useBotCounts } from '../bots/botsStore'
import { OpenBotArea } from '../bots/OpenBotArea'
import { showBot } from '../bots/openBotStore'
import { SendBotMenu, type BotToSend } from '../bots/SendBotMenu'
import { useBotMenu } from '../bots/useBotMenu'
import { SearchField, ToastLayer } from '../components/shared'
import { useAgentLaunch } from '../terminal/AgentLaunchContext'
import { QuitConfirmDialog } from '../workbench/QuitConfirmDialog'
import { AgentLaunchProvider } from '../terminal/AgentLaunchProvider'
import { Wall } from './Wall'
import '../bots/crew.css'
import './command-center.css'

export function CommandCenterApp() {
  return (
    <AgentLaunchProvider>
      <div className="cfab-wall-window">
        <OpenBotArea><WallPage /></OpenBotArea>
      </div>
      <ToastLayer />
      <QuitConfirmDialog />
    </AgentLaunchProvider>
  )
}

function WallPage() {
  const [query, setQuery] = useState('')
  const counts = useBotCounts()
  const { openAgentLaunch } = useAgentLaunch()
  const menu = useBotMenu({ open: showBot })
  async function send(bot: BotToSend): Promise<void> {
    if (bot.agentType === 'shell') return showBot((await window.cfab.sessions.spawn(bot)).id)
    const result = await openAgentLaunch({ kind: 'new', ...bot })
    if (result.kind === 'created') showBot(result.session.id)
  }
  return (
    <div className="cfab-bots-page">
      <header className="cfab-bots-page__head">
        <h1 className="cfab-bots-page__title">Bots</h1>
        <span aria-live="polite">{counts && countsText(counts)}</span>
        <SearchField className="cfab-bots-page__search" value={query} onChange={setQuery} placeholder="Find a bot or its work" />
        <SendBotMenu onSend={send} />
      </header>
      <div className="cfab-bots-page__wall">
        <Wall query={query} isPageShown onMenu={menu.openMenu} onEnd={menu.requestEnd} />
      </div>
      {menu.layer}
    </div>
  )
}

export default CommandCenterApp
