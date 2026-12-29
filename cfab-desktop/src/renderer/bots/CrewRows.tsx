import type { ReactNode } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { CARD_BUTTONS, NOT_CONNECTED, finishedLine, memoryText, restingLine, runNote, whereText } from '../../shared/bots/botText'
import { BotFace } from './BotFace'
import { BotWork } from './BotWork'
import type { BotCardProps } from './CrewCards'
import { NextStepOfBot } from './NextStepOfBot'
import { tooltipOf } from './tooltip'
import { Ticking } from './botClock'

export interface RestingRowProps extends BotCardProps {
  /** Undefined until it was read for the first time. */
  memory: number | undefined
  isTicked: boolean
  onTick: (isTicked: boolean) => void
}

interface RowProps extends BotCardProps {
  before?: ReactNode
  /** What stands beside the bot, up to its buttons. */
  facts: ReactNode
  lastButton: { text: string; act: 'rest' | 'end' }
}

function Row({ bot, menu, before, facts, lastButton }: RowProps) {
  const note = runNote(bot)
  return (
    <li className="cfab-crew-row" data-bot={bot.id} tabIndex={-1} onContextMenu={(event) => menu.openMenu(event, bot)}>
      {before}
      <span className="cfab-crew-row__face" title={tooltipOf(bot)}><BotFace job={bot.job} look={bot.look} size={34} /></span>
      <div className="cfab-crew-row__body">
        <div className="cfab-crew-row__what">
          <span className="cfab-crew-row__name" title={bot.name}>{bot.name}</span>
          <span className="cfab-crew-row__work">
            <BotWork bot={bot} onChange={() => menu.act('change-work', bot)} />
            {note && <span className="cfab-crew-row__note">{note}</span>}
          </span>
          <span className="cfab-crew-row__did" title={bot.doing}>{bot.doing}</span>
        </div>
        <div className="cfab-crew-row__rest">
          {facts}
          <span className="cfab-crew-row__fact">{whereText(bot)}</span>
          <NextStepOfBot bot={bot} />
          <button type="button" className="cfab-crew-button" onClick={() => menu.act('open', bot)}>Open</button>
          <button type="button" className="cfab-crew-button" onClick={() => menu.act(lastButton.act, bot)}>{lastButton.text}</button>
        </div>
      </div>
    </li>
  )
}

/** Only its button takes it out of the group, or new work. */
export function FinishedRow({ bot, menu }: BotCardProps) {
  return (
    <Row
      bot={bot}
      menu={menu}
      facts={<span className="cfab-crew-row__fact"><Ticking text={(now) => finishedLine(bot, now)} /></span>}
      lastButton={{ text: CARD_BUTTONS.rest, act: 'rest' }}
    />
  )
}

export function RestingRow({ bot, menu, memory, isTicked, onTick }: RestingRowProps) {
  return (
    <Row
      bot={bot}
      menu={menu}
      before={<input type="checkbox" checked={isTicked} aria-label={`Select ${bot.name}`} onChange={(event) => onTick(event.target.checked)} />}
      facts={(
        <>
          <span className="cfab-crew-row__fact"><Ticking text={(now) => restingLine(bot, now)} /></span>
          <span className="cfab-crew-row__fact">{memory === undefined ? '' : memoryText(memory)}</span>
        </>
      )}
      lastButton={{ text: 'End', act: 'end' }}
    />
  )
}

/** A bot in a terminal that this app cannot reach. */
export function NotConnectedRow({ bot, menu }: { bot: SessionInfo; menu: BotCardProps['menu'] }) {
  return (
    <li className="cfab-crew-row cfab-crew-row--not-connected" data-bot={bot.id} tabIndex={-1} onContextMenu={(event) => menu.openMenu(event, bot)}>
      <span className="cfab-crew-row__face" title={tooltipOf(bot)}><BotFace job={bot.job} look={bot.look} size={34} /></span>
      <span className="cfab-crew-row__name" title={bot.name}>{bot.name}</span>
      <span className="cfab-crew-row__reason">{NOT_CONNECTED}</span>
    </li>
  )
}
