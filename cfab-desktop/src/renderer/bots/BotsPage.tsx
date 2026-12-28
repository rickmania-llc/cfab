// The one page of the section Bots. Which of its views is shown is kept in the page's own parameters.
import { useEffect, useState } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import { ExternalLink } from 'lucide-react'
import type { BotsView } from '../../shared/ipc'
import { SearchField, ViewToggle } from '../components/shared'
import { Wall } from '../command-center/Wall'
import { useOpenTerminal } from '../hooks/useOpenTerminal'
import { useTerminalStore } from '../terminal/terminalStore'
import { Crew } from './Crew'
import { useCrewStore } from './crewStore'
import { EndedBots } from './EndedBots'
import { showBelow, WORKBENCH } from './openBot'
import { SendBotMenu } from './SendBotMenu'
import { useBotMenu } from './useBotMenu'
import './crew.css'

export interface BotsPageParams {
  view?: BotsView
}

const VIEWS = [{ value: 'crew', label: 'Crew' }, { value: 'wall', label: 'Wall' }]

export function BotsPage({ params: { view = 'crew' }, api }: IDockviewPanelProps<BotsPageParams>) {
  const { query, setQuery } = useCrewStore()
  const menu = useBotMenu(WORKBENCH)
  const send = useOpenTerminal()
  const openBelow = useTerminalStore((state) => (state.drawerOpen ? state.activeSessionId : null))
  const [isPageShown, setIsPageShown] = useState(api.isVisible)
  useEffect(() => {
    const listening = api.onDidVisibilityChange(({ isVisible }) => setIsPageShown(isVisible))
    return () => listening.dispose()
  }, [api])

  const show = (next: BotsView): void => api.updateParameters({ view: next })
  return (
    <div className="cfab-bots-page">
      <header className="cfab-bots-page__head">
        <h1 className="cfab-bots-page__title">Bots</h1>
        <ViewToggle value={view === 'wall' ? 'wall' : 'crew'} options={VIEWS} onChange={(next) => show(next as BotsView)} />
        {view === 'wall' && (
          <button
            type="button"
            className="cfab-crew-button"
            onClick={() => void window.cfab.windows.openCommandCenter().catch((error: unknown) => console.error('[bots] opening the Wall failed:', error))}
          >
            <ExternalLink size={14} /> Open in its own window
          </button>
        )}
        <SearchField className="cfab-bots-page__search" value={query} onChange={setQuery} placeholder="Find a bot or its work" />
        <SendBotMenu onSend={send} />
      </header>
      {view === 'wall'
        ? (
          <div className="cfab-bots-page__wall">
            <Wall query={query} isPageShown={isPageShown} openBelow={openBelow} onShowBelow={showBelow} onMenu={menu.openMenu} onEnd={menu.requestEnd} />
          </div>
        )
        : (
          <div className="cfab-bots-page__view">
            {view === 'ended'
              ? <EndedBots query={query} menu={menu} onBack={() => show('crew')} />
              : <Crew query={query} menu={menu} onShowEnded={() => show('ended')} />}
          </div>
        )}
      {menu.layer}
    </div>
  )
}

export default BotsPage
