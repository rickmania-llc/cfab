// The one page of the section Bots. Which of its views is shown is kept in the page's own parameters.
import type { IDockviewPanelProps } from 'dockview-react'
import type { BotsView } from '../../shared/ipc'
import { SearchField } from '../components/shared'
import { Crew } from './Crew'
import { useCrewStore } from './crewStore'
import { EndedBots } from './EndedBots'
import { SendBotMenu } from './SendBotMenu'
import { useBotMenu } from './useBotMenu'
import './crew.css'

export interface BotsPageParams {
  view?: BotsView
}

export function BotsPage({ params, api }: IDockviewPanelProps<BotsPageParams>) {
  const { query, setQuery } = useCrewStore()
  const menu = useBotMenu()
  const show = (view: BotsView): void => api.updateParameters({ view })
  return (
    <div className="cfab-bots-page">
      <header className="cfab-bots-page__head">
        <h1 className="cfab-bots-page__title">Bots</h1>
        <SearchField className="cfab-bots-page__search" value={query} onChange={setQuery} placeholder="Find a bot or its work" />
        <SendBotMenu />
      </header>
      <div className="cfab-bots-page__view">
        {params.view === 'ended'
          ? <EndedBots query={query} menu={menu} onBack={() => show('crew')} />
          : <Crew query={query} menu={menu} onShowEnded={() => show('ended')} />}
      </div>
      {menu.layer}
    </div>
  )
}

export default BotsPage
