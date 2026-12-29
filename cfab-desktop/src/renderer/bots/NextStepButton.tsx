import type { Feature } from '../../shared/types/planning'
import type { SessionInfo } from '../../shared/ipc'
import { stepButton } from '../../shared/bots/nextStep'
import { toastCliError } from '../components/shared'
import { toCliToast } from '../cliError'
import { useKnownRuns } from '../factory/knownRuns'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'
import { keepFromCard } from './keepFromCard'
import { useSendBot } from './useSendBot'

export interface NextStepButtonProps {
  epic: string
  /** Undefined while it is being read. */
  feature: Feature | null | undefined
  /** The bot on whose card the button stands. */
  from?: SessionInfo
  className?: string
}

/** Sends the bot that the feature needs next; nothing when it needs none. */
export function NextStepButton({ epic, feature, from, className = 'cfab-crew-button' }: NextStepButtonProps) {
  const runs = useKnownRuns()
  const send = useSendBot()
  const facts = feature && runs ? { epic, feature, runs } : undefined
  const button = stepButton(facts)
  if (!facts || !button) return null
  const { step, label, reason } = button
  const Icon = AGENT_TYPE_ICONS[step.job]
  return (
    <span onClick={keepFromCard} onKeyDown={keepFromCard}>
      <button
        type="button"
        className={className}
        disabled={reason !== null}
        title={reason ?? undefined}
        onClick={() => void send({ step, facts, on: facts.feature.name, from }).catch((error: unknown) => toastCliError(toCliToast(error)))}
      >
        <Icon size={13} aria-hidden="true" /> {label}
      </button>
    </span>
  )
}
