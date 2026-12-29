import { useState } from 'react'
import type { BotLink, SessionInfo, WorkRef } from '../../shared/ipc'
import { changeWork } from '../../shared/bots/workChoice'
import { PlainDialog } from './PlainDialog'
import { WorkPicker } from './WorkPicker'

function workOf(link: BotLink | undefined): WorkRef | null | undefined {
  if (!link) return null
  const { epic, feature, roadmap, project } = link
  if (epic && feature) return { kind: 'feature', epic, feature }
  if (epic && roadmap) return { kind: 'roadmap', epic, roadmap }
  return epic ? { kind: 'epic', epic } : project ? { kind: 'project', project } : undefined
}

export function ChangeWork({ bot, onClose }: { bot: SessionInfo; onClose: () => void }) {
  const [reason, setReason] = useState<string | null>(null)
  const [isPending, setIsPending] = useState(false)

  async function choose(work: WorkRef | null): Promise<void> {
    if (isPending) return
    setIsPending(true)
    setReason(null)
    const refusal = await changeWork((id, wanted) => window.cfab.sessions.relink(id, wanted), bot, work)
    setIsPending(false)
    if (refusal === null) onClose()
    else setReason(refusal)
  }

  return (
    <PlainDialog title={`Change the work of ${bot.name}`} isPending={isPending} onClose={onClose}>
      {reason && <p className="cfab-dialog__error" role="alert">{reason}</p>}
      <WorkPicker chosen={workOf(bot.link)} onChoose={({ work }) => void choose(work)} />
    </PlainDialog>
  )
}
