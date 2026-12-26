// Listed files are edited as two paths each. A source path is only ever written into the saved config: it
// is never resolved, opened, read, copied, stat-ed, logged or shown in a message.
import { Plus, Trash2 } from 'lucide-react'
import type { TestConfig } from '../../../shared/types/knowledge'
import { cx } from '../../components/shared/classNames'
import { addFile, listedFiles, patchFile, removeFile, type RefusalTarget } from './testConfigModel'
import './testConfigTab.css'

export interface ListedFilesEditorProps {
  config: TestConfig
  highlight: RefusalTarget | null
  onChange: (config: TestConfig) => void
}

export function ListedFilesEditor({ config, highlight, onChange }: ListedFilesEditorProps) {
  const files = listedFiles(config)
  const refused = highlight?.key === 'files'
  const malformed = config.files !== undefined && !Array.isArray(config.files)

  function outlined(index: number, field: 'source' | 'dest'): boolean {
    return refused && highlight?.index === index && (highlight.field === field || highlight.field === null)
  }

  return (
    <div className={cx('cfab-test-config__group', refused && highlight?.index === null && 'cfab-test-config__refused')}>
      <div className="cfab-test-config__group-header">
        <span className="cfab-test-config__group-title">Listed files</span>
        <span className="cfab-test-config__group-description">
          Copied into the worktree for the testing phase, then removed. The source is an absolute path, a path starting
          with <code>~/</code>, or a path relative to the project&apos;s registered folder. The destination is relative to
          the worktree and must be git-ignored.
        </span>
      </div>
      {malformed && <p className="cfab-test-config__warning">The file&apos;s files value is not a list; the CLI refuses it until it is fixed.</p>}
      <div className="cfab-test-config__rows">
        {files.map((file, index) => (
          <div key={index} className="cfab-test-config__row">
            <input
              type="text"
              aria-label={`Listed file ${index + 1} source`}
              placeholder="source"
              autoComplete="off"
              spellCheck={false}
              className={cx('cfab-test-config__input', outlined(index, 'source') && 'cfab-test-config__refused')}
              value={file.source}
              onChange={(event) => onChange(patchFile(config, index, { source: event.target.value }))}
            />
            <span className="cfab-test-config__row-arrow">→</span>
            <input
              type="text"
              aria-label={`Listed file ${index + 1} destination`}
              placeholder="destination in the worktree"
              autoComplete="off"
              spellCheck={false}
              className={cx('cfab-test-config__input', outlined(index, 'dest') && 'cfab-test-config__refused')}
              value={file.dest}
              onChange={(event) => onChange(patchFile(config, index, { dest: event.target.value }))}
            />
            <button
              type="button"
              className="cfab-test-config__row-remove"
              aria-label={`Remove listed file ${index + 1}`}
              onClick={() => onChange(removeFile(config, index))}
            >
              <Trash2 size={13} />
            </button>
          </div>
        ))}
      </div>
      <button type="button" className="cfab-test-config__add" onClick={() => onChange(addFile(config))}>
        <Plus size={13} /> Add listed file
      </button>
    </div>
  )
}

export default ListedFilesEditor
