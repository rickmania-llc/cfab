// DiffBlock (RD d8-shared-primitives R5). A clean port of
// `components/knowledge/DiffBlock.tsx` (re-implemented, never imported) --
// no router coupling in the source, so it ports alongside the MarkdownViewer
// MOD unchanged in behavior. Renders a unified `git diff` (the body of a
// ```diff fenced block) as a GitHub-style table with real source line-
// number gutters, grouped per file, each with a "Viewed" checkbox that
// collapses that file's body. Distinct from the standalone Monaco diff-
// viewer PANEL (D:13) -- this is the inline in-document diff renderer only.
import { useMemo, useState } from 'react'
import { cx } from './classNames'

type RowKind = 'meta' | 'hunk' | 'add' | 'del' | 'context'

interface DiffRow {
  kind: RowKind
  oldNo: number | null
  newNo: number | null
  text: string
}

interface DiffFile {
  label: string
  rows: DiffRow[]
  additions: number
  deletions: number
}

// @@ -oldStart[,oldCount] +newStart[,newCount] @@ [section heading]
const HUNK_RE = /^@@+ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/

// File-level metadata that's redundant once the file header row is shown.
const REDUNDANT_META_RE = /^(index |--- |\+\+\+ )/

function fileLabel(text: string): string {
  // "diff --git a/path b/path" -> "path" (prefer the new path).
  const match = text.match(/ b\/(.+)$/)
  return match ? match[1] : text.replace(/^diff --git /, '')
}

function parseDiff(diff: string): DiffFile[] {
  const files: DiffFile[] = []
  const lines = diff.replace(/\n$/, '').split('\n')
  let oldNo = 0
  let newNo = 0
  let inHunk = false
  let current: DiffFile | null = null

  for (const line of lines) {
    if (line.startsWith('diff --git')) {
      current = { label: fileLabel(line), rows: [], additions: 0, deletions: 0 }
      files.push(current)
      inHunk = false
      continue
    }

    if (current === null) {
      current = { label: '', rows: [], additions: 0, deletions: 0 }
      files.push(current)
    }

    const hunk = HUNK_RE.exec(line)
    if (hunk) {
      oldNo = parseInt(hunk[1], 10)
      newNo = parseInt(hunk[2], 10)
      inHunk = true
      current.rows.push({ kind: 'hunk', oldNo: null, newNo: null, text: line })
      continue
    }

    if (!inHunk) {
      if (REDUNDANT_META_RE.test(line)) continue
      current.rows.push({ kind: 'meta', oldNo: null, newNo: null, text: line })
      continue
    }

    const marker = line[0]
    if (marker === '+') {
      current.rows.push({ kind: 'add', oldNo: null, newNo, text: line })
      current.additions += 1
      newNo += 1
    } else if (marker === '-') {
      current.rows.push({ kind: 'del', oldNo, newNo: null, text: line })
      current.deletions += 1
      oldNo += 1
    } else if (marker === '\\') {
      current.rows.push({ kind: 'meta', oldNo: null, newNo: null, text: line })
    } else {
      current.rows.push({ kind: 'context', oldNo, newNo, text: line })
      oldNo += 1
      newNo += 1
    }
  }

  return files
}

function DiffRowView({ row }: { row: DiffRow }) {
  if (row.kind === 'hunk') {
    return (
      <tr>
        <td colSpan={3} className="cfab-diff__hunk">
          {row.text}
        </td>
      </tr>
    )
  }

  if (row.kind === 'meta') {
    return (
      <tr>
        <td colSpan={3} className="cfab-diff__meta">
          {row.text}
        </td>
      </tr>
    )
  }

  return (
    <tr className={row.kind === 'add' ? 'cfab-diff__row--add' : row.kind === 'del' ? 'cfab-diff__row--del' : ''}>
      <td className="cfab-diff__gutter">{row.oldNo ?? ''}</td>
      <td className="cfab-diff__gutter cfab-diff__gutter--new">{row.newNo ?? ''}</td>
      <td
        className={cx(
          'cfab-diff__text',
          row.kind === 'add' && 'cfab-diff__text--add',
          row.kind === 'del' && 'cfab-diff__text--del'
        )}
      >
        {row.text}
      </td>
    </tr>
  )
}

export interface DiffBlockProps {
  diff: string
}

export function DiffBlock({ diff }: DiffBlockProps) {
  const files = useMemo(() => parseDiff(diff), [diff])
  const [viewed, setViewed] = useState<Record<number, boolean>>({})

  const toggleViewed = (index: number): void =>
    setViewed((prev) => ({ ...prev, [index]: !prev[index] }))

  return (
    <div className="cfab-diff">
      <table className="cfab-diff__table">
        {files.map((file, fileIndex) => {
          const isViewed = !!viewed[fileIndex]
          return (
            <tbody key={fileIndex}>
              <tr>
                <td colSpan={3} className={cx('cfab-diff__file-header', isViewed && 'cfab-diff__file-header--viewed')}>
                  <div className="cfab-diff__file-header-row">
                    <span className="cfab-diff__file-label">{file.label || '(diff)'}</span>
                    <span className="cfab-diff__file-stats">
                      {file.additions > 0 && <span className="cfab-diff__additions">+{file.additions}</span>}
                      {file.deletions > 0 && <span className="cfab-diff__deletions">-{file.deletions}</span>}
                      <label className="cfab-diff__viewed-toggle" title="Mark as viewed (collapse this file)">
                        <input type="checkbox" checked={isViewed} onChange={() => toggleViewed(fileIndex)} />
                        Viewed
                      </label>
                    </span>
                  </div>
                </td>
              </tr>
              {!isViewed && file.rows.map((row, rowIndex) => <DiffRowView key={rowIndex} row={row} />)}
            </tbody>
          )
        })}
      </table>
    </div>
  )
}

export default DiffBlock
