import { ConfirmDialog } from '../components/shared'
import { BotFace } from './BotFace'
import { useSecondBotQuestion } from './secondBotStore'

export function SecondBotQuestion() {
  const { second, answer } = useSecondBotQuestion()
  const bot = second?.bot
  return (
    <div className="cfab-second-bot">
      <ConfirmDialog
        isOpen={second !== null}
        isPending={false}
        variant="default"
        title={second?.text ?? ''}
        message={bot && (
          <span className="cfab-second-bot__bot">
            <BotFace job={bot.job} look={bot.look} need={bot.need} size={44} />
            <span>{bot.name}{bot.doing && <small>{bot.doing}</small>}</span>
          </span>
        )}
        confirmLabel="Open it"
        other={{ label: 'Send another', onClick: () => answer('send') }}
        onConfirm={() => answer('open')}
        onClose={() => answer('cancel')}
      />
    </div>
  )
}
