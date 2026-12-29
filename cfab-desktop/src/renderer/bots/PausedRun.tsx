import { useState } from 'react'
import type { SessionInfo } from '../../shared/ipc'
import type { BotCard } from '../../shared/bots/botCard'
import { UNKNOWN_WHETHER } from '../../shared/bots/botText'
import type { RunReply } from '../../shared/runStatus'
import { ConfirmDialog } from '../components/shared'
import { useResumeInTerminal } from '../factory/useResumeInTerminal'

export interface PausedRunProps {
  bot: SessionInfo
  card: Pick<BotCard, 'pause' | 'replies'>
  onRefused: (reason: string) => void
}

/** What stands in the way of a paused run, and the replies to its bot. */
export function PausedRun({ bot, card: { pause, replies }, onRefused }: PausedRunProps) {
  const [isSending, setIsSending] = useState(false)
  const [asked, setAsked] = useState<RunReply | null>(null)

  async function send({ text }: RunReply): Promise<void> {
    setAsked(null)
    setIsSending(true)
    const refusal = await window.cfab.sessions.reply(bot.id, text).catch(() => UNKNOWN_WHETHER)
    setIsSending(false)
    if (refusal !== null) onRefused(refusal)
  }

  return (
    <>
      <dl className="cfab-paused-run">
        {pause.map(({ label, text }) => <div key={label}><dt>{label}</dt><dd>{text}</dd></div>)}
      </dl>
      {replies.length > 0 && (
        <div className="cfab-crew-card__actions">
          {replies.map((reply, at) => (
            <button
              key={reply.text}
              type="button"
              className={`cfab-crew-button${at === 0 ? ' cfab-crew-button--needs-you' : ''}`}
              disabled={isSending}
              onClick={() => (reply.asksFirst ? setAsked(reply) : void send(reply))}
            >
              {reply.label}
            </button>
          ))}
        </div>
      )}
      <ConfirmDialog
        isOpen={asked !== null}
        isPending={false}
        title="Cancel the run?"
        message="The factory run ends for good. What it has built so far stays in its branch."
        confirmLabel="Cancel the run"
        cancelLabel="Keep it"
        onConfirm={() => { if (asked) void send(asked) }}
        onClose={() => setAsked(null)}
      />
    </>
  )
}

/** A new factory bot takes the run up, after the question that this always asks. */
export function ResumeRun({ bot: { run }, label }: { bot: SessionInfo; label: string }) {
  const { requestResume, confirmDialog } = useResumeInTerminal()
  if (!run) return null
  const subject = { run_id: run.id, status: run.status, testing_pause: run.paused ? {} : null, epic_slug: run.epic, feature_slug: run.feature }
  return (
    <>
      <button type="button" className="cfab-crew-button" onClick={() => requestResume(subject)}>{label}</button>
      {confirmDialog}
    </>
  )
}
