import { useRef, useState } from 'react'
import { Plus } from 'lucide-react'
import type { InitialIntent, WorkflowName } from '../../shared/ipc'
import { ContextMenu } from '../components/shared'
import { TERMINAL_SPAWN_OPTIONS, type TerminalSpawnOption } from '../terminal/terminalSpawnOptions'
import { AGENT_TYPE_ICONS } from '../terminal/agentTypeIcon'

const WORDS: Partial<Record<TerminalSpawnOption['agentType'], string>> = {
  planner: 'Planner',
  knowledge: 'Knowledge',
  factory: 'Factory',
  review: 'Review'
}

export type BotToSend = { agentType: 'shell' } | { agentType: WorkflowName; intent: InitialIntent }

export interface SendBotMenuProps {
  onSend: (bot: BotToSend) => Promise<unknown>
  /** Shows only the plus, in a button of this look. */
  buttonClass?: string
}

export function SendBotMenu({ onSend, buttonClass }: SendBotMenuProps) {
  const button = useRef<HTMLButtonElement>(null)
  const [at, setAt] = useState<{ x: number; y: number } | null>(null)

  function send({ agentType, intent }: TerminalSpawnOption): void {
    const wanted = agentType === 'shell' ? { agentType } as const : { agentType, intent: intent! }
    void onSend(wanted).catch((error: unknown) => console.error('[bots] sending a bot failed:', error))
  }

  function open(): void {
    const box = button.current?.getBoundingClientRect()
    setAt({ x: box?.left ?? 0, y: (box?.bottom ?? 0) + 4 })
  }

  return (
    <>
      {buttonClass
        ? (
          <button ref={button} type="button" className={buttonClass} title="Send a bot" aria-label="Send a bot" onClick={open}>
            <Plus size={18} />
          </button>
        )
        : (
          <button ref={button} type="button" className="cfab-crew-button cfab-crew-button--primary" onClick={open}>
            <Plus size={14} /> Send a bot
          </button>
        )}
      {at && (
        <ContextMenu
          x={at.x}
          y={at.y}
          items={TERMINAL_SPAWN_OPTIONS.map((option) => ({
            label: WORDS[option.agentType] ?? option.label,
            icon: AGENT_TYPE_ICONS[option.agentType],
            isApart: option.agentType === 'shell',
            action: () => send(option)
          }))}
          onClose={() => setAt(null)}
        />
      )}
    </>
  )
}
