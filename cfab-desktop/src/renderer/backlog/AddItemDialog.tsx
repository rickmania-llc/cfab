import { useState } from 'react'
import { PlainDialog } from '../bots/PlainDialog'
import { capital } from '../../shared/backlog/backlogRows'
import { addOutcome } from '../../shared/backlog/backlogText'
import { IMPACTS, TYPES } from '../../shared/backlog/backlogView'
import { holdBacklog } from './backlogStore'
import { callCli } from './useBacklogActs'

export interface AddItemDialogProps {
  project: string
  onOpen: (item: string) => void
  onClose: () => void
}

const EMPTY = { title: '', type: 'bug' as string, impact: 'medium' as string, description: '', consequence: '', path: '', line: '' }

export function AddItemDialog({ project, onOpen, onClose }: AddItemDialogProps) {
  const [form, setForm] = useState(EMPTY)
  const [isPending, setIsPending] = useState(false)
  const [refused, setRefused] = useState<string | null>(null)
  const [known, setKnown] = useState<{ item: string; text: string } | null>(null)
  const set = (change: Partial<typeof EMPTY>): void => {
    setForm({ ...form, ...change })
    setKnown(null)
  }

  async function send(asNew: boolean): Promise<void> {
    setIsPending(true)
    setRefused(null)
    const { title, type, impact, description, consequence, path, line } = form
    const place = path.trim() ? { path: path.trim(), ...(line ? { line: Number(line) } : {}) } : undefined
    const outcome = addOutcome(await callCli('backlogAdd', { project, item: { title: title.trim(), type, impact, description, consequence, place }, asNew }))
    setIsPending(false)
    if (outcome.kind === 'refused') return setRefused(outcome.text)
    if (outcome.kind === 'known') return setKnown(outcome)
    holdBacklog(project, { said: outcome.text })
    onClose()
  }

  return (
    <PlainDialog
      title="Add an item"
      className="cfab-backlog-wide"
      isPending={isPending}
      onClose={onClose}
      actions={
        known ? (
          <>
            <button type="button" className="cfab-dialog__btn cfab-dialog__btn--secondary" disabled={isPending} onClick={() => void send(true)}>File it all the same</button>
            <button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" onClick={() => { onClose(); onOpen(known.item) }}>Open {known.item}</button>
          </>
        ) : (
          <button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={isPending || form.title.trim() === ''} onClick={() => void send(false)}>Add</button>
        )
      }
    >
      <div className="cfab-backlog-form">
        <label className="cfab-backlog-form__field">Title<input autoFocus value={form.title} onChange={(event) => set({ title: event.target.value })} /></label>
        <div className="cfab-backlog-form__line">
          <label className="cfab-backlog-form__field">
            Type
            <select value={form.type} onChange={(event) => set({ type: event.target.value })}>{TYPES.map((type) => <option key={type} value={type}>{capital(type)}</option>)}</select>
          </label>
          <label className="cfab-backlog-form__field">
            Impact
            <select value={form.impact} onChange={(event) => set({ impact: event.target.value })}>{IMPACTS.map((impact) => <option key={impact} value={impact}>{capital(impact)}</option>)}</select>
          </label>
        </div>
        <label className="cfab-backlog-form__field">What is wrong<textarea rows={4} value={form.description} onChange={(event) => set({ description: event.target.value })} /></label>
        <label className="cfab-backlog-form__field">What it can lead to<textarea rows={2} value={form.consequence} onChange={(event) => set({ consequence: event.target.value })} /></label>
        <div className="cfab-backlog-form__line">
          <label className="cfab-backlog-form__field cfab-backlog-form__field--wide">File<input className="cfab-backlog-mono" value={form.path} onChange={(event) => set({ path: event.target.value })} /></label>
          <label className="cfab-backlog-form__field">Line<input type="number" min={1} step={1} value={form.line} onChange={(event) => set({ line: event.target.value })} /></label>
        </div>
        {known && <p className="cfab-backlog-notice" role="status">{known.text}</p>}
        {refused && <div className="cfab-dialog__error" role="alert">{refused}</div>}
      </div>
    </PlainDialog>
  )
}
