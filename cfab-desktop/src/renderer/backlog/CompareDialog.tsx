import { useId, useState, type DragEvent } from 'react'
import { FileText, X } from 'lucide-react'
import type { AgentClient } from '../../shared/agentLaunch'
import { compareStart, EMPTY_FORM, LONGEST_SENDER, type ChosenFile } from '../../shared/backlog/compareRows'
import { PlainDialog } from '../bots/PlainDialog'
import { cx } from '../components/shared/classNames'
import { BotChoice } from './BotChoice'
import { callCli } from './useBacklogActs'
import { useClients } from './useClients'
import type { ProposalBots } from './useProposals'

export interface CompareDialogProps {
  project: string
  /** People whose lists were here before. */
  senders: readonly string[]
  start: ProposalBots['start']
  onClose: () => void
}

/** One byte over the CLI's limit is enough for its own refusal, however large the file is. */
const ENOUGH = 1024 * 1024 + 1

export function CompareDialog({ project, senders, start, onClose }: CompareDialogProps) {
  const [form, setForm] = useState(EMPTY_FORM)
  const [isPending, setIsPending] = useState(false)
  const [isOver, setIsOver] = useState(false)
  const [client, setClient] = useState<AgentClient>()
  const clients = useClients()
  const names = useId()
  const { canCompare, list, name, fileText } = compareStart(form)
  const take = (file: ChosenFile | null): void => setForm((before) => ({ ...before, file, refused: null }))

  async function choose(): Promise<void> {
    const path = await window.cfab.cli.pickOpenFile({ title: 'Compare a list' })
    if (path) take({ name: path.split(/[\\/]/).at(-1) ?? path, size: await window.cfab.cli.fileSize(path), source: { path } })
  }

  async function handleDrop(event: DragEvent): Promise<void> {
    event.preventDefault()
    setIsOver(false)
    const [file] = event.dataTransfer.files
    if (!file) return
    const { name: dropped, size } = file
    try {
      take({ name: dropped, size, source: { bytes: new Uint8Array(await file.slice(0, ENOUGH).arrayBuffer()) } })
    } catch {
      setForm((before) => ({ ...before, refused: `${dropped} could not be read.` }))
    }
  }

  async function compare(): Promise<void> {
    setIsPending(true)
    setForm((before) => ({ ...before, refused: null }))
    const refused = await start('compare', {
      make: () => callCli('backlogCompare', { project, from: form.sender.trim(), name, list }), onMade: onClose
    }, client ?? clients[0])
    setIsPending(false)
    if (refused) setForm((before) => ({ ...before, refused }))
  }

  return (
    <PlainDialog
      title={`Compare a list with ${project}`}
      className="cfab-backlog-wide"
      isPending={isPending}
      onClose={onClose}
      actions={<button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={isPending || !canCompare} onClick={() => void compare()}>Compare</button>}
    >
      <div className="cfab-backlog-form">
        <div
          className={cx('cfab-backlog-drop', isOver && 'cfab-backlog-drop--over')}
          onDragOver={(event) => { event.preventDefault(); setIsOver(true) }}
          onDragLeave={() => setIsOver(false)}
          onDrop={(event) => void handleDrop(event)}
        >
          <FileText size={20} aria-hidden="true" />
          {fileText ? (
            <p>
              <strong>{fileText}</strong>{' '}
              <button type="button" className="cfab-backlog-icon" aria-label="Take the file out" title="Take the file out" onClick={() => take(null)}><X size={14} aria-hidden="true" /></button>
            </p>
          ) : <p>Drop a file here, or paste the list below</p>}
          <button type="button" className="cfab-backlog-btn" onClick={() => void choose()}>Choose a file</button>
        </div>
        <textarea
          className="cfab-backlog-paste" rows={5} aria-label="The list" placeholder="- [ ] Coupons can be used twice…" value={form.text} disabled={form.file !== null}
          onChange={(event) => setForm({ ...form, text: event.target.value, refused: null })}
        />
        <div className="cfab-backlog-form__line">
          <label className="cfab-backlog-form__field">
            Who is it from?
            <input list={names} maxLength={LONGEST_SENDER} value={form.sender} onChange={(event) => setForm({ ...form, sender: event.target.value, refused: null })} />
            <datalist id={names}>{senders.map((sender) => <option key={sender} value={sender} />)}</datalist>
          </label>
          <BotChoice job="Review" clients={clients} value={client} onChange={setClient} />
        </div>
        <p className="cfab-backlog-muted">It can be a list from CFAB or any list someone wrote. A bot reads it and checks new entries in your code. Nothing changes in your backlog until you accept.</p>
        {form.refused && <div className="cfab-dialog__error" role="alert">{form.refused}</div>}
      </div>
    </PlainDialog>
  )
}
