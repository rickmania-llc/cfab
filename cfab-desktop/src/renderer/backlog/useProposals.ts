import { useMemo, useState } from 'react'
import { flushSync } from 'react-dom'
import type { AgentClient } from '../../shared/agentLaunch'
import { accept, botForProposal, decide, startProposal, writeQueue, type ProposalStart, type Written } from '../../shared/backlog/compareRows'
import type { BacklogDecision } from '../../shared/types/cli'
import { toastCliError } from '../components/shared'
import { holdBacklog } from './backlogStore'
import { callCli } from './useBacklogActs'
import { useBacklogLaunch } from './useBacklogLaunch'

type ProposalKind = 'compare' | 'fill'

export interface ProposalBots {
  /** Makes a proposal and sends its bot. Gives the CLI's words when it was refused. */
  start: (kind: ProposalKind, start: Pick<ProposalStart, 'make' | 'onMade'>, client?: AgentClient) => Promise<string | null>
  sendAgain: (kind: ProposalKind, id: string) => void
  discard: (id: string) => Promise<boolean>
  /** The proposal whose launch the user has not confirmed, or has just called off. */
  unsent: string | null
}

export function useProposalBots(project: string, onOpen: (id: string) => void): ProposalBots {
  const launch = useBacklogLaunch()
  const [unsent, setUnsent] = useState<string | null>(null)
  const bots = useMemo((): Omit<ProposalBots, 'unsent'> => {
    const discard = async (proposal: string): Promise<boolean> => {
      const result = await callCli('backlogDiscard', { project, proposal })
      if (!result.ok) toastCliError(result)
      return result.ok
    }
    return {
      discard,
      start: (kind, { make, onMade }, client) => startProposal({
        // The launch dialog gives the focus back to whatever has it now, so the one that asked closes and gives it back first.
        make, onMade: () => flushSync(onMade), open: onOpen, discard, hold: setUnsent,
        send: (proposal) => launch({ kind, project, proposal }, client)
      }),
      sendAgain: (kind, id) => void botForProposal(false, () => launch({ kind, project, proposal: id }), () => discard(id))
    }
  }, [project, launch, onOpen])
  return { ...bots, unsent }
}

export interface ProposalWrites {
  /** The choices that are sent and not in the shown proposal yet, by entry or group. */
  sent: Readonly<Record<string, BacklogDecision>>
  isPending: boolean
  refused: string | null
  choose: (decisions: BacklogDecision[]) => void
  acceptAll: (said: string) => Promise<void>
}

const NOTHING_SENT: ProposalWrites['sent'] = {}

/** What a click on a page of a proposal writes. The page shows the stored state again after each. */
export function useProposalWrites(project: string, { id, revision }: { id: string; revision: number }, readAgain: () => void): ProposalWrites {
  const [state, setState] = useState({ sent: NOTHING_SENT, answered: 0, waiting: 0, refused: null as string | null })
  const [inTurn] = useState(writeQueue)

  const send = async (write: (at: { project: string; proposal: string; revision: number }) => Promise<Written>): Promise<string | null> => {
    setState((before) => ({ ...before, waiting: before.waiting + 1, refused: null }))
    const { revision: now, said } = await inTurn(revision, (seen) => write({ project, proposal: id, revision: seen }))
    setState((before) => ({ sent: said ? NOTHING_SENT : before.sent, answered: said ? 0 : now, waiting: before.waiting - 1, refused: said ?? before.refused }))
    return said
  }

  const isStillSent = state.waiting > 0 || state.answered > revision
  return {
    sent: isStillSent ? state.sent : NOTHING_SENT, isPending: state.waiting > 0, refused: state.refused,
    choose: (decisions) => {
      if (decisions.length === 0) return
      const given = Object.fromEntries(decisions.map((decision) => [String(decision.entry ?? decision.group), decision]))
      setState((before) => ({ ...before, sent: { ...(isStillSent ? before.sent : {}), ...given } }))
      void send((at) => decide(at, decisions, callCli, readAgain))
    },
    acceptAll: async (said) => {
      if ((await send((at) => accept(at, callCli, readAgain))) === null) holdBacklog(project, { said })
    }
  }
}
