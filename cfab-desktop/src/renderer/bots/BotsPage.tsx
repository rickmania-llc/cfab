// The one page of the section Bots. Which of its views is shown is kept in the page's own parameters.
import { useEffect, useState } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import { ExternalLink } from 'lucide-react'
import { BOTS_VIEWS, botsViewOf } from '../../shared/bots/views'
import type { BotsView } from '../../shared/ipc'
import { SearchField, ViewToggle } from '../components/shared'
import { Wall } from '../command-center/Wall'
import { Crew } from './Crew'
import { useCrewStore } from './crewStore'
import { EndedBots } from './EndedBots'
import { Floor } from './Floor'
import { WORKBENCH } from './openBot'
import { SendBotMenu } from './SendBotMenu'
import { useBotMenu } from './useBotMenu'
import './crew.css'

export interface BotsPageParams {
  view?: BotsView
}

export function BotsPage({ params, api }: IDockviewPanelProps<BotsPageParams>) {
  const view = botsViewOf(params.view)
  const { query, setQuery } = useCrewStore()
  const menu = useBotMenu(WORKBENCH)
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
        <ViewToggle value={view === 'ended' ? 'crew' : view} options={BOTS_VIEWS} onChange={(next) => show(next as BotsView)} />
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
        <SendBotMenu />
      </header>
      {view === 'wall'
        ? (
          <div className="cfab-bots-page__wall">
            <Wall query={query} isPageShown={isPageShown} onMenu={menu.openMenu} onEnd={menu.requestEnd} />
          </div>
        )
        : (
          <div className="cfab-bots-page__view">
            {view === 'ended' && <EndedBots query={query} menu={menu} onBack={() => show('crew')} />}
            {view === 'floor' && <Floor query={query} isShown={isPageShown} onShowCrew={() => show('crew')} />}
            {view === 'crew' && <Crew isShown={isPageShown} query={query} menu={menu} onShowEnded={() => show('ended')} />}
          </div>
        )}
      {menu.layer}
    </div>
  )
}

export default BotsPage
