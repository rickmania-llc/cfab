import { useState, type ReactNode } from 'react'
import { Trash2 } from 'lucide-react'
import { ConfirmDialog } from '../components/shared'
import { MoreMenu } from './MoreMenu'
import { useKeptFocus } from './useKeptFocus'

export interface ProposalFrameProps {
  project: string
  title: string
  text: string
  refused: string | null
  discardText: string
  /** Where there is a further button beside the main one, `Discard` goes to the menu at the title. */
  isDiscardInMenu?: boolean
  onBack: () => void
  discard: () => Promise<boolean>
  children: ReactNode
  foot: ReactNode
  acts: ReactNode
}

/** A page in the backlog's tab for something that waits for the user. */
export function ProposalFrame({ project, title, text, refused, discardText, isDiscardInMenu = false, onBack, discard, children, foot, acts }: ProposalFrameProps) {
  const [isAsked, setIsAsked] = useState(false)
  const [isPending, setIsPending] = useState(false)
  const kept = useKeptFocus<HTMLElement>()

  async function handleDiscard(): Promise<void> {
    setIsPending(true)
    const isGone = await discard()
    setIsPending(false)
    setIsAsked(false)
    if (isGone) onBack()
  }

  return (
    <section {...kept} className="cfab-backlog-proposal" aria-label={title}>
      <header>
        <button type="button" className="cfab-backlog-link" onClick={onBack}><span aria-hidden="true">←</span> Back to the backlog of {project}</button>
        <h2>{title} <small>{text}</small></h2>
        {isDiscardInMenu && <MoreMenu items={[{ label: 'Discard', icon: Trash2, destructive: true, action: () => setIsAsked(true) }]} />}
      </header>
      {refused && <p className="cfab-backlog-notice" role="alert">{refused}</p>}
      <div className="cfab-backlog-proposal__body" tabIndex={-1} data-focus-home>{children}</div>
      <footer>
        <p>{foot}</p>
        {!isDiscardInMenu && <button type="button" className="cfab-backlog-btn cfab-backlog-btn--last" onClick={() => setIsAsked(true)}>Discard</button>}
        {acts}
      </footer>
      <ConfirmDialog title="Discard it?" message={discardText} confirmLabel="Discard" isOpen={isAsked} isPending={isPending} onConfirm={() => void handleDiscard()} onClose={() => setIsAsked(false)} />
    </section>
  )
}
