// Asks before the app closes over something that would end with it. It is in every window that can be the last one.
import { useEffect, useState } from 'react'
import { Terminal as TerminalIcon } from 'lucide-react'
import type { QuitRequestedPayload } from '../../shared/ipc'
import { quitWords } from '../../shared/bots/botText'
import { BotFace } from '../bots/BotFace'
import { useSession } from '../bots/botsStore'
import { ConfirmDialog } from '../components/shared'

export function QuitConfirmDialog() {
  const [question, setQuestion] = useState<QuitRequestedPayload | null>(null)
  const [isPending, setIsPending] = useState(false)

  useEffect(() => window.cfab.events.on('quit:requested', setQuestion), [])

  function handleConfirm(): void {
    setIsPending(true)
    void window.cfab.app
      .confirmQuit()
      .catch((error: unknown) => console.error('[quit] quitting failed:', error))
      .finally(() => {
        setIsPending(false)
        setQuestion(null)
      })
  }

  function handleClose(): void {
    if (isPending) return
    setQuestion(null)
    void window.cfab.app.cancelQuit().catch((error: unknown) => console.error('[quit] cancelling failed:', error))
  }

  const words = question && quitWords(question)
  return (
    <ConfirmDialog
      title="Quit CFAB?"
      message={
        <>
          <p className="cfab-end-question">{words?.lead}</p>
          <ul className="cfab-quit-list">
            {question?.ending.map((each) => <EndingRow key={each.id} {...each} />)}
          </ul>
          {words?.staying && <p className="cfab-end-question">{words.staying}</p>}
        </>
      }
      confirmLabel={words?.button}
      isOpen={question !== null}
      isPending={isPending}
      onConfirm={handleConfirm}
      onClose={handleClose}
    />
  )
}

function EndingRow({ id, name, what, job }: QuitRequestedPayload['ending'][number]) {
  const session = useSession(id)
  return (
    <li className="cfab-quit-list__row">
      {session && session.agentType !== 'shell'
        ? <BotFace job={job} look={session.look} need={session.need} size={24} isHidden />
        : <TerminalIcon size={16} aria-hidden="true" />}
      <span className="cfab-quit-list__name" title={name}>{name}</span>
      <span className="cfab-quit-list__what">{what}</span>
    </li>
  )
}

export default QuitConfirmDialog
