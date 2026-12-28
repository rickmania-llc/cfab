// The dialog that names a bot. It stands in three pages, two of them without a workbench.
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import { goBackLine, renameStep } from '../../shared/bots/botText'
import './bots.css'

const LONGEST = 200

export type RenamedBot = Pick<SessionInfo, 'id' | 'name' | 'nameWithout'>

export function RenameDialog({ bot, onClose }: { bot: RenamedBot; onClose: () => void }) {
  const [typed, setTyped] = useState(bot.name)
  const [reason, setReason] = useState<string | null>(null)
  const [isPending, setIsPending] = useState(false)
  const dialog = useRef<HTMLFormElement>(null)
  const field = useRef<HTMLInputElement>(null)
  const step = renameStep(bot, typed)
  const goBack = goBackLine(bot)

  useEffect(() => {
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null
    field.current?.focus()
    field.current?.select()
    return () => before?.focus()
  }, [])

  async function send(): Promise<void> {
    if (isPending || step.do === 'nothing') return
    if (step.do === 'close') return onClose()
    setIsPending(true)
    setReason(null)
    try {
      const refusal = await window.cfab.sessions.rename(bot.id, step.do === 'rename' ? step.name : null)
      if (refusal === null) onClose()
      else setReason(refusal)
    } catch (error) {
      setReason(error instanceof Error ? error.message : String(error))
    } finally {
      setIsPending(false)
    }
  }

  function handleKeyDown(event: KeyboardEvent): void {
    event.stopPropagation()
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape' && !isPending) onClose()
    if (event.key !== 'Tab') return
    const stops = [...(dialog.current?.querySelectorAll<HTMLElement>('input, button:not(:disabled)') ?? [])]
    const next = stops.indexOf(document.activeElement as HTMLElement) + (event.shiftKey ? -1 : 1)
    event.preventDefault()
    stops.at(next % stops.length)?.focus()
  }

  return (
    <div className="cfab-dialog-overlay" data-cfab-modal-active="true">
      <form
        ref={dialog}
        className="cfab-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Rename bot"
        onKeyDown={handleKeyDown}
        onSubmit={(event) => {
          event.preventDefault()
          void send()
        }}
      >
        <div className="cfab-dialog__header"><h2 className="cfab-dialog__title">Rename bot</h2></div>
        <div className="cfab-dialog__body">
          <label className="cfab-rename">
            Name
            <input ref={field} value={typed} maxLength={LONGEST} readOnly={isPending} onChange={(event) => setTyped(event.target.value)} />
          </label>
          {goBack && <p className="cfab-rename__hint">{goBack}</p>}
          {reason && <div className="cfab-dialog__error" role="alert">{reason}</div>}
          <div className="cfab-dialog__actions">
            <button type="button" className="cfab-dialog__btn cfab-dialog__btn--cancel" disabled={isPending} onClick={onClose}>Cancel</button>
            <button type="submit" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={isPending || step.do === 'nothing'}>Rename</button>
          </div>
        </div>
      </form>
    </div>
  )
}
