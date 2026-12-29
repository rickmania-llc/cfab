import { useState } from 'react'
import { Terminal } from 'lucide-react'
import type { WorkRef } from '../../shared/ipc'
import { SEND_CHOICES, canWorkOnNothing, startOn, type SendChoice } from '../../shared/bots/sendChoices'
import { toCliToast } from '../cliError'
import { toastCliError } from '../components/shared'
import * as factoryApi from '../factory/factoryApi'
import { getFeature } from '../planning/planningStore'
import { BotFace } from './BotFace'
import { PlainDialog } from './PlainDialog'
import { useSendBot } from './useSendBot'
import { WorkPicker } from './WorkPicker'

export interface SendBotDialogProps {
  onClose: () => void
  /** The work, when the dialog is opened on it. */
  work?: { ref: WorkRef; title: string }
}

/** Asks for the job and its work; what the start itself needs is asked after it. */
export function SendBotDialog({ onClose, work: given }: SendBotDialogProps) {
  const [job, setJob] = useState<SendChoice['agentType']>('planner')
  const [chosen, setChosen] = useState<WorkRef | null | undefined>(null)
  const [reason, setReason] = useState<string | null>(null)
  const [isPending, setIsPending] = useState(false)
  const send = useSendBot()
  const choices = given ? SEND_CHOICES.filter(({ agentType }) => agentType === 'planner' || agentType === 'factory' || agentType === 'review') : SEND_CHOICES
  const work = given ? given.ref : chosen

  function choose(next: SendChoice['agentType']): void {
    setJob(next)
    setReason(null)
    setChosen(next !== 'shell' && canWorkOnNothing(next) ? null : undefined)
  }

  async function start(): Promise<void> {
    if (isPending || (job !== 'shell' && work === undefined)) return
    setIsPending(true)
    setReason(null)
    try {
      const wanted = job === 'shell' ? { agentType: job } as const : await startOn({
        feature: getFeature,
        runs: async () => (await factoryApi.getRuns()).runs,
        project: (id) => window.cfab.store.getProject(id)
      }, job, work ?? null)
      onClose()
      // The launch dialog gives the focus back to whatever has it now, so this one gives it back first.
      setTimeout(() => void send(wanted).catch((error: unknown) => toastCliError(toCliToast(error))), 0)
    } catch (error) {
      setIsPending(false)
      setReason(error instanceof Error ? error.message : String(error))
    }
  }

  return (
    <PlainDialog
      title={given ? `Send a bot to ${given.title}` : 'Send a bot'}
      isPending={isPending}
      onClose={onClose}
      actions={<button type="button" className="cfab-dialog__btn cfab-dialog__btn--confirm" disabled={isPending || (job !== 'shell' && work === undefined)} onClick={() => void start()}>Go on</button>}
    >
      <div className="cfab-send-bot__jobs" role="group" aria-label="Job">
        {choices.map(({ agentType, name }) => (
          <button key={agentType} type="button" className="cfab-send-bot__job" aria-pressed={agentType === job} onClick={() => choose(agentType)}>
            {agentType === 'shell' ? <Terminal size={34} aria-hidden="true" /> : <BotFace job={agentType} look="working" size={40} isHidden />}
            {name}
          </button>
        ))}
      </div>
      {reason && <p className="cfab-dialog__error" role="alert">{reason}</p>}
      {!given && job !== 'shell' && <WorkPicker key={job} job={job} hasNone={canWorkOnNothing(job)} chosen={chosen} onChoose={(choice) => setChosen(choice.work)} />}
    </PlainDialog>
  )
}
