import { useState } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { cardOf, type CardButton, type Refusals } from '../../shared/bots/botCard'
import { duration, whereText, workingLine } from '../../shared/bots/botText'
import { BotFace } from './BotFace'
import { BotWork } from './BotWork'
import { BotRequests } from './BotRequests'
import { HelperHeads } from './HelperHeads'
import { IndexBar } from './IndexBar'
import { NextStepOfBot } from './NextStepOfBot'
import { PausedRun, ResumeRun } from './PausedRun'
import { RunBars } from './RunBars'
import { Ticking } from './botClock'
import { tooltipOf } from './tooltip'
import type { BotMenu } from './useBotMenu'

export interface BotCardProps {
  bot: SessionInfo
  menu: BotMenu
}

/** What came back from a bot: an answer's until the next one goes out, a reply's as long as the same pause lasts. */
function useRefusals({ run }: SessionInfo): [Refusals, (next: Refusals) => void] {
  const pause = `${run?.id} ${run?.pausedAt}`
  const [said, setSaid] = useState<Refusals & { pause?: string }>({})
  return [{ answer: said.answer, reply: said.pause === pause ? said.reply : null }, (next) => setSaid({ ...next, pause })]
}

export function NeedsYouCard({ bot, menu }: BotCardProps) {
  return (
    <article data-bot={bot.id} tabIndex={-1} className="cfab-crew-card cfab-crew-card--needs-you" aria-label={`${bot.name}: ${cardOf(bot)?.headline}`} onContextMenu={(event) => menu.openMenu(event, bot)}>
      <span className="cfab-crew-card__face" title={tooltipOf(bot)}>
        <BotFace job={bot.job} look={bot.look} need={bot.need} size={68} />
      </span>
      <div className="cfab-crew-card__body">
        <header className="cfab-crew-card__head">
          <h3 className="cfab-crew-card__name">{bot.name}</h3>
          <span className="cfab-crew-card__since"><Ticking text={(now) => duration(now - bot.since)} /></span>
        </header>
        <BotWork bot={bot} onChange={() => menu.act('change-work', bot)} />
        <NeedsBody bot={bot} menu={menu} />
      </div>
    </article>
  )
}

/** What a bot needs and how to give it, the same in Crew and over a face on the work. */
export function NeedsBody({ bot, menu }: BotCardProps) {
  const [refusals, setRefusals] = useRefusals(bot)
  const card = cardOf(bot, refusals)
  if (!card) return null
  const reason = menu.reasons[bot.id]
  const hasAnswers = card.replies.length > 0 || card.blocks.some(({ way }) => way !== null)
  return (
    <>
      <p className="cfab-crew-card__headline">{card.headline}</p>
      {(reason ? [reason] : card.lines).map((line) => <p key={line} className="cfab-crew-card__line">{line}</p>)}
      <BotRequests bot={bot} blocks={card.blocks} onRefused={(answer) => setRefusals({ answer })} />
      {bot.need === 'run-paused' && <PausedRun bot={bot} card={card} onRefused={(reply) => setRefusals({ reply })} />}
      <div className="cfab-crew-card__actions">
        {card.buttons.map((button, at) => <CardButtonOf key={button} button={button} isMain={at === 0 && !hasAnswers} bot={bot} menu={menu} />)}
        <NextStepOfBot bot={bot} />
        {bot.need !== 'stopped-unexpectedly' && <span className="cfab-crew-card__where">{whereText(bot)}</span>}
      </div>
    </>
  )
}

function CardButtonOf({ button, isMain, bot, menu }: BotCardProps & { button: CardButton; isMain: boolean }) {
  if (button === 'resume-run') return <ResumeRun bot={bot} label={bot.need === 'run-paused' ? 'Resume the run' : 'Resume its run'} />
  const { label, act, isOff } = {
    desk: { label: 'Go to its desk', act: () => menu.act('open', bot), isOff: false },
    open: { label: 'Open', act: () => menu.act('open', bot), isOff: false },
    rest: { label: 'Set to resting', act: () => menu.act('rest', bot), isOff: false },
    reopen: { label: 'Reopen', act: () => menu.act('reopen', bot), isOff: menu.isPending },
    dismiss: { label: 'Dismiss', act: () => menu.dismiss([bot]), isOff: false }
  }[button]
  return <button type="button" className={`cfab-crew-button${isMain ? ' cfab-crew-button--needs-you' : ''}`} disabled={isOff} onClick={act}>{label}</button>
}

export function WorkingCard({ bot, menu }: BotCardProps) {
  return (
    <article data-bot={bot.id} tabIndex={-1} className="cfab-crew-card cfab-crew-card--working" aria-label={bot.name} onContextMenu={(event) => menu.openMenu(event, bot)}>
      <header className="cfab-crew-card__top">
        <span className="cfab-crew-card__face" title={tooltipOf(bot)}><BotFace job={bot.job} look={bot.look} size={50} /></span>
        <div className="cfab-crew-card__title">
          <h3 className="cfab-crew-card__name">{bot.name}</h3>
          <BotWork bot={bot} onChange={() => menu.act('change-work', bot)} />
        </div>
        <button type="button" className="cfab-crew-button" onClick={() => menu.act('open', bot)}>Open</button>
      </header>
      {bot.run?.status === 'running' && <RunBars run={bot.run} />}
      {bot.job === 'index' && <IndexBar bot={bot} />}
      {bot.doing && <p className="cfab-crew-card__line">{bot.doing}</p>}
      <HelperHeads bot={bot} />
      <p className="cfab-crew-card__where"><Ticking text={(now) => workingLine(bot, now)} /></p>
    </article>
  )
}
