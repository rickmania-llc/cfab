// GitFileDiff -- the `git-file-diff` tab: one file side by side, as it was where the branch forked (the merge-base)
// and as it is on the branch, both read whole from git. It follows the project's git watch, so a branch that moves
// updates the diff in place without losing the scroll position.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import { Columns2, FileCode, FileQuestion, Rows2 } from 'lucide-react'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js'
import './monacoEnv'
import type { GitBlob, GitFileComparison } from '../../shared/types/git'
import { EmptyState, MarkdownSkeleton } from '../components/shared'
import { getEffectiveAppearance } from '../components/shared/appearanceRuntime'
import { useTopic } from '../hooks/useTopic'
import { openDocument } from '../workbench/openDocument'
import { registerRefitOnVisible } from '../workbench/panelRegistry'
import { useWorkbenchStore } from '../workbench/workbenchStore'
import { codeViewerDocument, shortRef } from './codeDocuments'
import { useGitQuery } from './hooks/useGit'
import { monacoFontOptions, monacoThemeName, registerMonacoEditor, syncMonacoAppearance } from './monacoTheme'
import { joinSourcePath } from './sourcePath'
import './code.css'

export interface GitFileDiffPanelParams {
  root: string
  projectId: string
  base: string
  head: string
  relPath: string
  /** The path at the base side when the file was renamed. */
  oldRelPath?: string
}

const INLINE_KEY = 'cfab-desktop-git-diff-inline'

function readInline(): boolean {
  try {
    return window.localStorage.getItem(INLINE_KEY) === 'inline'
  } catch {
    return false
  }
}

function writeInline(inline: boolean): void {
  try {
    window.localStorage.setItem(INLINE_KEY, inline ? 'inline' : 'side-by-side')
  } catch {
    /* best-effort */
  }
}

// Each side gets its own scheme and query, so it never shares a model with a code-viewer tab of the same file.
function sideUri(root: string, relPath: string, ref: string, side: 'original' | 'modified'): monaco.Uri {
  return monaco.Uri.file(joinSourcePath(root, relPath)).with({
    scheme: 'cfab-git-diff',
    query: `ref=${encodeURIComponent(ref)}&side=${side}`
  })
}

function unviewable(blob: GitBlob): boolean {
  return Boolean(blob.binary || blob.tooLarge)
}

function changeLabel(data: GitFileComparison, renamed: boolean): string {
  if (!data.original.exists) return 'added'
  if (!data.modified.exists) return 'deleted'
  return renamed ? 'renamed' : 'modified'
}

export function GitFileDiff({ api, params }: IDockviewPanelProps<GitFileDiffPanelParams>) {
  const { root, projectId, base, head, relPath, oldRelPath } = params
  const containerRef = useRef<HTMLDivElement | null>(null)
  const editorRef = useRef<monaco.editor.IStandaloneDiffEditor | null>(null)
  const [inline, setInline] = useState(readInline)
  const dockApi = useWorkbenchStore((state) => state.dockviewApi)

  useTopic(`git:${projectId}`, { root })
  const { data } = useGitQuery(
    ['git', projectId, 'file-diff', root, base, head, relPath, oldRelPath ?? ''],
    () => window.cfab.git.compareFile(root, base, head, relPath, oldRelPath),
    true
  )
  const showable = Boolean(data?.ok && !unviewable(data.original) && !unviewable(data.modified))
  const originalRef = data?.mergeBase ?? base
  const originalKey = showable ? sideUri(root, oldRelPath ?? relPath, originalRef, 'original').toString() : ''
  const modifiedKey = showable ? sideUri(root, relPath, head, 'modified').toString() : ''
  const latest = useRef(data)
  // Read only inside effects, for the content a freshly created model starts with.
  // eslint-disable-next-line react-hooks/refs
  latest.current = data

  useEffect(() => {
    if (!containerRef.current) return undefined
    syncMonacoAppearance()
    const appearance = getEffectiveAppearance()
    const editor = monaco.editor.createDiffEditor(containerRef.current, {
      readOnly: true,
      originalEditable: false,
      automaticLayout: true,
      renderSideBySide: !readInline(),
      maxComputationTime: 5000,
      ignoreTrimWhitespace: false,
      theme: monacoThemeName(appearance.theme),
      ...monacoFontOptions(appearance)
    })
    editorRef.current = editor
    const unregister = registerMonacoEditor(editor)
    return () => {
      unregister()
      editor.setModel(null)
      editor.dispose()
      editorRef.current = null
    }
  }, [])

  useEffect(() => {
    const disposable = registerRefitOnVisible(api, () => editorRef.current?.layout())
    return () => disposable.dispose()
  }, [api])

  useEffect(() => {
    editorRef.current?.updateOptions({ renderSideBySide: !inline })
  }, [inline])

  // Models are keyed by URI; the diff editor must let go of them before they are disposed, or Monaco throws.
  useEffect(() => {
    const editor = editorRef.current
    const current = latest.current
    if (!editor || !originalKey || !modifiedKey || !current?.ok) return undefined
    const created: monaco.editor.ITextModel[] = []
    const modelFor = (key: string, content: string): monaco.editor.ITextModel => {
      const uri = monaco.Uri.parse(key)
      const existing = monaco.editor.getModel(uri)
      if (existing) return existing
      const model = monaco.editor.createModel(content, undefined, uri)
      created.push(model)
      return model
    }
    editor.setModel({
      original: modelFor(originalKey, current.original.content),
      modified: modelFor(modifiedKey, current.modified.content)
    })
    return () => {
      editorRef.current?.setModel(null)
      for (const model of created) model.dispose()
    }
  }, [originalKey, modifiedKey])

  useEffect(() => {
    const model = editorRef.current?.getModel()
    if (!model || !data?.ok) return
    if (model.original.getValue() !== data.original.content) model.original.setValue(data.original.content)
    if (model.modified.getValue() !== data.modified.content) model.modified.setValue(data.modified.content)
  }, [data])

  function toggleInline(): void {
    setInline(!inline)
    writeInline(!inline)
  }

  function openAtHead(): void {
    if (dockApi) openDocument(dockApi, codeViewerDocument(root, relPath, { ref: head, base, projectId }))
  }

  let notice: ReactNode = null
  if (!data) notice = <MarkdownSkeleton />
  else if (!data.ok) {
    notice = (
      <EmptyState
        icon={FileQuestion}
        message="Could not compare this file"
        hint={data.error === 'unknown-ref' ? `${shortRef(base)} or ${shortRef(head)} no longer exists` : data.error}
      />
    )
  } else if (!showable) {
    notice = (
      <EmptyState
        icon={FileCode}
        message={data.original.binary || data.modified.binary ? 'Binary file' : 'File too large to compare'}
        hint="Only text files can be compared side by side."
      />
    )
  }

  return (
    <div className="cfab-git-file-diff">
      <div className="cfab-git-file-diff__header">
        <span className="cfab-git-file-diff__path" title={relPath}>
          {oldRelPath ? `${oldRelPath} → ${relPath}` : relPath}
        </span>
        {data?.ok && <span className={`cfab-git-file-diff__status cfab-git-file-diff__status--${changeLabel(data, Boolean(oldRelPath))}`}>{changeLabel(data, Boolean(oldRelPath))}</span>}
        <span
          className="cfab-git-file-diff__refs"
          title={data?.mergeBase ? `Left: where ${head} forked from ${base} (${data.mergeBase}). Right: ${head}.` : `Left: ${base}. Right: ${head}.`}
        >
          {data?.mergeBase ? `${shortRef(base)} @ ${shortRef(originalRef)}` : shortRef(base)} ↔ {shortRef(head)}
        </span>
        <span className="cfab-git-file-diff__spacer" />
        {data?.modified.exists && (
          <button type="button" className="cfab-diff-header__toggle" onClick={openAtHead} title={`Open the file at ${shortRef(head)}`} aria-label="Open file">
            <FileCode size={13} aria-hidden="true" />
          </button>
        )}
        <button
          type="button"
          className="cfab-diff-header__toggle"
          onClick={toggleInline}
          title={inline ? 'Show side by side' : 'Show inline'}
          aria-label={inline ? 'Show side by side' : 'Show inline'}
        >
          {inline ? <Columns2 size={13} aria-hidden="true" /> : <Rows2 size={13} aria-hidden="true" />}
        </button>
      </div>
      {notice}
      <div ref={containerRef} className="cfab-git-file-diff__editor" style={{ display: notice ? 'none' : undefined }} />
    </div>
  )
}

export default GitFileDiff
