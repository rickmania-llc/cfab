// The question before an end, for one session or several. A list holds one of these rather than one per row.
import { useCallback, useState, type ReactNode } from 'react'
import { endQuestion } from '../../shared/bots/botText'
import type { EndFacts, SessionInfo } from '../../shared/ipc'
import { ConfirmDialog } from '../components/shared'

export interface EndBotsOptions {
  /** For the surface's own teardown, once a session is gone. */
  onEnded?: (id: string) => void
}

export interface EndBots {
  requestEnd: (sessions: readonly SessionInfo[]) => void
  dialog: ReactNode
  /** For surfaces that handle keys ahead of the dialog. */
  isOpen: boolean
  /** Stands in for the dialog's own Escape; does nothing while sessions are ending. */
  dismiss: () => void
}

function messageOf(error: unknown): string {
  const raw = error instanceof Error ? error.message : String(error)
  return raw.replace(/^Error invoking remote method '[^']*':\s*/, '').replace(/^Error:\s*/, '')
}

export function useEndBots({ onEnded }: EndBotsOptions = {}): EndBots {
  const [facts, setFacts] = useState<EndFacts[] | null>(null)
  const [reasons, setReasons] = useState<string[]>([])
  const [isPending, setIsPending] = useState(false)

  function requestEnd(sessions: readonly SessionInfo[]): void {
    setReasons([])
    void window.cfab.sessions
      .endFacts(sessions.map(({ id }) => id))
      // One that has ended by itself since needs no question.
      .then((found) => setFacts(found.length > 0 ? found : null))
      .catch((error: unknown) => console.error('[bots] asking what an end means failed:', error))
  }

  async function handleConfirm(): Promise<void> {
    if (!facts) return
    setReasons([])
    setIsPending(true)
    try {
      const results = await window.cfab.sessions.end(facts.map(({ id }) => id))
      const failed = results.filter(({ reason }) => reason !== null)
      setReasons(failed.map(({ reason }) => reason ?? ''))
      setFacts(failed.length > 0 ? facts.filter(({ id }) => failed.some((each) => each.id === id)) : null)
      for (const { id, reason } of results) if (reason === null) onEnded?.(id)
    } catch (error) {
      setReasons([messageOf(error)])
    } finally {
      setIsPending(false)
    }
  }

  const dismiss = useCallback((): void => {
    if (isPending) return
    setFacts(null)
    setReasons([])
  }, [isPending])

  const question = facts && endQuestion(facts)
  const dialog = (
    <ConfirmDialog
      isOpen={question !== null}
      isPending={isPending}
      title={question?.title ?? ''}
      message={
        <>
          {question?.bots.map(({ id, name, sentences }) => (
            <p key={id} className="cfab-end-question">
              {question.bots.length > 1 && <strong>{name}: </strong>}
              {sentences.join(' ')}
            </p>
          ))}
          {reasons.length > 0 && (
            <div className="cfab-dialog__error" role="alert">
              {reasons.map((reason) => <div key={reason}>{reason}</div>)}
            </div>
          )}
        </>
      }
      confirmLabel={question?.button}
      variant="destructive"
      onConfirm={() => void handleConfirm()}
      onClose={dismiss}
    />
  )

  return { requestEnd, dialog, isOpen: question !== null, dismiss }
}
