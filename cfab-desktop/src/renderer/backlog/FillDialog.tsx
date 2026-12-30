import { useState } from 'react'
import type { AgentClient } from '../../shared/agentLaunch'
import type { FillOffer } from '../../shared/backlog/firstFill'
import { PlainDialog } from '../bots/PlainDialog'
import { BotChoice } from './BotChoice'
import { callCli } from './useBacklogActs'
import { useClients } from './useClients'
import type { ProposalBots } from './useProposals'

export function FillDialog({ project, offer, start, onClose }: { project: string; offer: FillOffer; start: ProposalBots['start']; onClose: () => void }) {
  const [client, setClient] = useState<AgentClient>()
  const [isPending, setIsPending] = useState(false)
  const [refused, setRefused] = useState<string | null>(null)
  const clients = useClients()

  async function fill(): Promise<void> {
    setIsPending(true)
    setRefused(null)
    const said = await start('fill', { make: () => callCli('backlogGather', { project }), onMade: onClose }, client ?? clients[0])
    setIsPending(false)
    setRefused(said)
  }

  return (
    <PlainDialog
      title={offer.button}
      isPending={isPending}
      onClose={onClose}
      actions={<button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={isPending} onClick={() => void fill()}>Send the bot</button>}
    >
      <div className="cfab-backlog-form">
        <p>{offer.text} A bot checks each one in the code of today. You see the result first, and nothing is kept until you say so.</p>
        <BotChoice job="Review" clients={clients} value={client} onChange={setClient} />
        {refused && <div className="cfab-dialog__error" role="alert">{refused}</div>}
      </div>
    </PlainDialog>
  )
}
