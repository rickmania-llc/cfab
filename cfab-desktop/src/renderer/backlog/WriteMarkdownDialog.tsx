import { useState } from 'react'
import { markdownCall, markdownContent, writtenText } from '../../shared/backlog/several'
import type { BacklogRow } from '../../shared/backlogShapes'
import { PlainDialog } from '../bots/PlainDialog'
import { toast } from '../components/shared'
import { callCli } from './useBacklogActs'
import { useAsked } from './useAsked'

export interface WriteMarkdownDialogProps {
  project: string
  rows: readonly BacklogRow[]
  shown: readonly BacklogRow[]
  marks: readonly string[]
  onClose: () => void
}

export function WriteMarkdownDialog({ project, rows, shown, marks, onClose }: WriteMarkdownDialogProps) {
  const [isWithAll, setIsWithAll] = useState(false)
  const { isPending, refused, ask } = useAsked(onClose)
  const content = markdownContent(rows, shown, marks, isWithAll)
  const hasSome = isWithAll || content.leftOut !== null

  async function write(): Promise<void> {
    const out = await window.cfab.cli.pickSaveFile({ title: 'Write as Markdown', defaultPath: `${project}-backlog.md`, filters: [{ name: 'Markdown', extensions: ['md'] }] })
    if (!out) return
    await ask(async () => {
      const result = await callCli('backlogMarkdown', markdownCall(project, content, out, isWithAll))
      if (!result.ok) return result.message ?? 'The file could not be written.'
      toast({ message: writtenText(result), variant: 'success', durationMs: 15000 })
      return null
    })
  }

  return (
    <PlainDialog
      title="Write as Markdown"
      isPending={isPending}
      onClose={onClose}
      actions={<button type="button" className="cfab-dialog__btn cfab-dialog__btn--primary" disabled={isPending || content.items.length === 0} onClick={() => void write()}>Choose a file…</button>}
    >
      <div className="cfab-backlog-form">
        <p>{marks.length > 0 ? 'The selected items.' : 'All items that the filter shows.'} {content.text}</p>
        {content.leftOut && <p className="cfab-backlog-notice">{content.leftOut}</p>}
        {hasSome && <label><input type="checkbox" checked={isWithAll} onChange={(event) => setIsWithAll(event.target.checked)} /> Write the vulnerabilities and the items of an unsure type too</label>}
        {refused && <div className="cfab-dialog__error" role="alert">{refused}</div>}
      </div>
    </PlainDialog>
  )
}
