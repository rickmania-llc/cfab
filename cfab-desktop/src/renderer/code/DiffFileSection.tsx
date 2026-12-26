// DiffFileSection -- one changed file in the diff body: a sticky header with a Viewed checkbox, then its hunks.
import { Fragment, forwardRef, useMemo } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { cx } from '../components/shared/classNames'
import type { DiffViewMode } from './DiffHeader'
import { changedSpan, splitRows, type PatchFile, type PatchLine } from './patch'
import './code.css'

export interface DiffFileSectionProps {
  file: PatchFile
  viewMode: DiffViewMode
  collapsed: boolean
  viewed: boolean
  onToggleCollapsed: () => void
  onToggleViewed: () => void
}

const STATUS_LABEL: Partial<Record<PatchFile['status'], string>> = {
  added: 'added',
  deleted: 'deleted',
  renamed: 'renamed',
  binary: 'binary'
}

const MARKER: Record<PatchLine['kind'], string> = { add: '+', del: '−', context: ' ' }

function LineText({ line, partner }: { line: PatchLine; partner: PatchLine | undefined }) {
  const span = partner ? changedSpan(line.text, partner.text) : null
  return (
    <>
      <span className="cfab-diff__marker" aria-hidden="true">
        {MARKER[line.kind]}
      </span>
      {span ? (
        <>
          {line.text.slice(0, span[0])}
          <mark className="cfab-diff__word">{line.text.slice(span[0], span[1])}</mark>
          {line.text.slice(span[1])}
        </>
      ) : (
        line.text
      )}
    </>
  )
}

function CodeCell({ line, partner }: { line: PatchLine | null; partner?: PatchLine }) {
  return (
    <td className={cx('cfab-diff__code', line ? `cfab-diff__code--${line.kind}` : 'cfab-diff__code--empty')}>
      {line && <LineText line={line} partner={partner} />}
    </td>
  )
}

function NumberCell({ line, value }: { line: PatchLine | null; value: number | null | undefined }) {
  return <td className={cx('cfab-diff__num', line && `cfab-diff__num--${line.kind}`)}>{value ?? ''}</td>
}

function SplitTable({ file }: { file: PatchFile }) {
  return (
    <table className="cfab-diff__table cfab-diff__table--split">
      <colgroup>
        <col className="cfab-diff__num-col" />
        <col />
        <col className="cfab-diff__num-col" />
        <col />
      </colgroup>
      <tbody>
        {file.hunks.map((hunk, hunkIndex) => (
          <Fragment key={hunkIndex}>
            <tr className="cfab-diff__hunk">
              <td colSpan={4}>{hunk.header}</td>
            </tr>
            {splitRows(hunk.lines).map((row, rowIndex) => {
              const changed = row.left !== row.right
              return (
                <tr key={rowIndex}>
                  <NumberCell line={row.left} value={row.left?.oldNumber} />
                  <CodeCell line={row.left} partner={changed ? (row.right ?? undefined) : undefined} />
                  <NumberCell line={row.right} value={row.right?.newNumber} />
                  <CodeCell line={row.right} partner={changed ? (row.left ?? undefined) : undefined} />
                </tr>
              )
            })}
          </Fragment>
        ))}
      </tbody>
    </table>
  )
}

function UnifiedTable({ file }: { file: PatchFile }) {
  // Inline view still highlights the changed words between each deletion and the addition it pairs with.
  const partners = useMemo(() => {
    const map = new Map<PatchLine, PatchLine>()
    for (const hunk of file.hunks) {
      for (const row of splitRows(hunk.lines)) {
        if (row.left && row.right && row.left !== row.right) {
          map.set(row.left, row.right)
          map.set(row.right, row.left)
        }
      }
    }
    return map
  }, [file])

  return (
    <table className="cfab-diff__table cfab-diff__table--unified">
      <colgroup>
        <col className="cfab-diff__num-col" />
        <col className="cfab-diff__num-col" />
        <col />
      </colgroup>
      <tbody>
        {file.hunks.map((hunk, hunkIndex) => (
          <Fragment key={hunkIndex}>
            <tr className="cfab-diff__hunk">
              <td colSpan={3}>{hunk.header}</td>
            </tr>
            {hunk.lines.map((line, lineIndex) => (
              <tr key={lineIndex}>
                <NumberCell line={line} value={line.oldNumber} />
                <NumberCell line={line} value={line.newNumber} />
                <CodeCell line={line} partner={partners.get(line)} />
              </tr>
            ))}
          </Fragment>
        ))}
      </tbody>
    </table>
  )
}

export const DiffFileSection = forwardRef<HTMLElement, DiffFileSectionProps>(function DiffFileSection(
  { file, viewMode, collapsed, viewed, onToggleCollapsed, onToggleViewed },
  ref
) {
  const label = STATUS_LABEL[file.status]
  const title = file.status === 'renamed' && file.oldPath ? `${file.oldPath} → ${file.path}` : file.path

  return (
    <section ref={ref} className={cx('cfab-diff__file', viewed && 'cfab-diff__file--viewed')} data-path={file.path}>
      <header className="cfab-diff__file-header">
        <button
          type="button"
          className="cfab-diff__collapse"
          onClick={onToggleCollapsed}
          aria-expanded={!collapsed}
          aria-label={collapsed ? `Expand ${file.path}` : `Collapse ${file.path}`}
        >
          {collapsed ? <ChevronRight size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
        </button>
        <span className="cfab-diff__path" title={title}>
          {title}
        </span>
        {label && <span className={cx('cfab-diff__badge', `cfab-diff__badge--${file.status}`)}>{label}</span>}
        <span className="cfab-diff__spacer" />
        <span className="cfab-diff-header__stats">
          <span className="cfab-diff-header__added">+{file.additions}</span>{' '}
          <span className="cfab-diff-header__removed">−{file.deletions}</span>
        </span>
        <label className="cfab-diff__viewed">
          <input type="checkbox" checked={viewed} onChange={onToggleViewed} />
          Viewed
        </label>
      </header>
      {!collapsed &&
        (file.status === 'binary' ? (
          <p className="cfab-diff__note">Binary file, not shown.</p>
        ) : file.hunks.length === 0 ? (
          <p className="cfab-diff__note">No content changes.</p>
        ) : viewMode === 'split' ? (
          <SplitTable file={file} />
        ) : (
          <UnifiedTable file={file} />
        ))}
    </section>
  )
})
