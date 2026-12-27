// CodeViewer -- the read-only Monaco document panel, showing a file from disk or as of a git ref. The model is
// fetched with `getModel` before `createModel`, since `createModel` throws on a duplicate URI (a StrictMode
// remount hits that), and the language is inferred from the path's extension. A live reload mutates the same model
// in place, keeping scroll and selection, rather than recreating it.
import { useEffect, useRef, useState } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import { FileQuestion } from 'lucide-react'
import type { GitLineChangeResult } from '../../shared/types/git'
// `editor.api`, because the bare `monaco-editor` import brings in the language services (see `monacoEnv.ts`).
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js'
import './monacoEnv'
import { EmptyState } from '../components/shared'
import { getEffectiveAppearance } from '../components/shared/appearanceRuntime'
import { registerRefitOnVisible } from '../workbench/panelRegistry'
import { getActiveUniverse, switchUniverse } from '../workbench/universeStore'
import { useWorkbenchStore } from '../workbench/workbenchStore'
import { useGitViewStore } from './gitViewStore'
import { useCodeFile } from './hooks/useCodeFile'
import { useLineChanges } from './hooks/useLineChanges'
import { monacoFontOptions, monacoThemeName, registerMonacoEditor, syncMonacoAppearance } from './monacoTheme'
import { joinSourcePath } from './sourcePath'
import { shortRef } from './codeDocuments'
import { ViewerHeader } from './ViewerHeader'
import './code.css'

/** Identity only: the panel re-reads the file from these on restore. */
export interface CodeViewerPanelParams {
  root?: string
  relPath?: string
  /** 1-based line to reveal and select (a `project-id:path:line` citation); re-revealed when it changes. */
  line?: number
  /** Last line of a `:line-line` citation range. */
  endLine?: number
  /** Show the file as of this git ref (a branch, `HEAD` or a commit) instead of the working tree. */
  ref?: string
  /** The project the root belongs to, so the view follows its git watch. */
  projectId?: string
  /** With `ref`, the branch whose fork point the change markers compare against (HEAD when omitted). */
  base?: string
}

// Change markers in the line-decoration gutter, VS Code-style: a bar for added and modified lines, a notch where
// lines were removed. An untracked file is entirely new.
function markerDecorations(result: GitLineChangeResult, lineCount: number): monaco.editor.IModelDeltaDecoration[] {
  const last = Math.max(lineCount, 1)
  const clamp = (line: number): number => Math.min(Math.max(line, 1), last)
  const bar = (start: number, end: number, kind: 'added' | 'modified'): monaco.editor.IModelDeltaDecoration => ({
    range: new monaco.Range(clamp(start), 1, clamp(end), 1),
    options: { isWholeLine: true, linesDecorationsClassName: `cfab-gutter cfab-gutter--${kind}` }
  })
  if (result.untracked) return [bar(1, last, 'added')]
  return result.changes.map((change) => {
    if (change.kind !== 'deleted') return bar(change.start, change.end, change.kind)
    const line = clamp(change.start)
    const className = change.start === 0 ? 'cfab-gutter cfab-gutter--deleted-top' : 'cfab-gutter cfab-gutter--deleted'
    return { range: new monaco.Range(line, 1, line, 1), options: { linesDecorationsClassName: className } }
  })
}

// A ref gets its own URI scheme, so the branch version of a file never shares a model with the working copy.
function modelUri(absolutePath: string, ref: string | undefined): monaco.Uri {
  const uri = monaco.Uri.file(absolutePath)
  return ref ? uri.with({ scheme: 'cfab-git', query: `ref=${encodeURIComponent(ref)}` }) : uri
}

const READ_ONLY_MESSAGE = { value: 'Read-only — opened from the code-navigator' }

/** For example `typescript` -> `TypeScript`. */
function languageDisplayName(languageId: string): string {
  const found = monaco.languages.getLanguages().find((lang) => lang.id === languageId)
  return found?.aliases?.[0] ?? languageId
}

// Only from inside the Code section: revealing from a tab in another section would swap that section's tabs away.
function revealInNavigator(root: string, projectId: string | undefined, relPath: string): void {
  const dockApi = useWorkbenchStore.getState().dockviewApi
  if (!dockApi || getActiveUniverse() !== 'code') return
  const store = useGitViewStore.getState()
  if (store.resolution?.path !== root) {
    if (!projectId) return
    store.selectProject(projectId)
  }
  store.requestReveal(relPath)
  switchUniverse(dockApi, 'code')
}

export function CodeViewer({ api, params }: IDockviewPanelProps<CodeViewerPanelParams>) {
  const { root, relPath, line, endLine, ref, projectId, base } = params
  const containerRef = useRef<HTMLDivElement | null>(null)
  const editorRef = useRef<monaco.editor.IStandaloneCodeEditor | null>(null)
  const [languageLabel, setLanguageLabel] = useState<string | undefined>(undefined)

  const { content, exists, isLoading, reloadToken, binary, tooLarge } = useCodeFile(root, relPath, ref, projectId)
  const absolutePath = root && relPath ? joinSourcePath(root, relPath) : undefined
  const uriKey = absolutePath ? modelUri(absolutePath, ref).toString() : undefined
  const contentReady = content !== undefined
  const hasFile = Boolean(root && relPath)
  const unviewable = Boolean(binary || tooLarge)
  const showEditor = hasFile && (isLoading || exists) && !unviewable
  const lineChanges = useLineChanges(root, relPath, { ref, base, projectId, enabled: exists && !unviewable })
  const decorationsRef = useRef<monaco.editor.IEditorDecorationsCollection | null>(null)

  // Once per mount. The container is always rendered, only hidden, so that the ref is set even with no file open.
  useEffect(() => {
    if (!containerRef.current) return undefined
    syncMonacoAppearance()
    const appearance = getEffectiveAppearance()
    const editor = monaco.editor.create(containerRef.current, {
      readOnly: true,
      domReadOnly: true,
      readOnlyMessage: READ_ONLY_MESSAGE,
      automaticLayout: true,
      theme: monacoThemeName(appearance.theme),
      ...monacoFontOptions(appearance)
    })
    editorRef.current = editor
    const unregister = registerMonacoEditor(editor)
    return () => {
      unregister()
      editor.dispose()
      editorRef.current = null
    }
  }, [])

  // Dockview keeps this panel's DOM while it is hidden but never calls `layout()`, so do it when it shows again.
  useEffect(() => {
    const disposable = registerRefitOnVisible(api, () => editorRef.current?.layout())
    return () => disposable.dispose()
  }, [api])

  // Keyed on the file and on the first content, not on every change of it. `getModel` comes first because
  // `createModel` throws on a duplicate URI, which a remount can cause.
  useEffect(() => {
    if (!editorRef.current || !absolutePath || content === undefined || unviewable) return undefined
    const uri = modelUri(absolutePath, ref)
    let createdHere = false
    let model = monaco.editor.getModel(uri)
    if (model) {
      if (model.getValue() !== content) model.setValue(content)
    } else {
      model = monaco.editor.createModel(content, undefined, uri)
      createdHere = true
    }
    editorRef.current.setModel(model)
    setLanguageLabel(languageDisplayName(model.getLanguageId()))
    const ownedModel = model
    return () => {
      // Only the run that created the model disposes it, so that it is not disposed twice.
      if (createdHere) ownedModel.dispose()
    }
    // `content` is left out: the live-reload effect below updates the same model in place.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uriKey, contentReady, unviewable])

  // Runs after the model effect above, so the model for this file is already attached.
  useEffect(() => {
    const editor = editorRef.current
    const model = editor?.getModel()
    if (!editor || !model || !line || !contentReady) return
    const first = Math.min(Math.max(line, 1), model.getLineCount())
    const last = Math.min(Math.max(endLine ?? first, first), model.getLineCount())
    editor.revealLineInCenter(first)
    editor.setSelection(new monaco.Selection(first, 1, last, model.getLineMaxColumn(last)))
  }, [line, endLine, uriKey, contentReady])

  // Redrawn after the model or its text changes, since both can shift which lines the markers belong on.
  useEffect(() => {
    const editor = editorRef.current
    const model = editor?.getModel()
    if (!editor || !model) return
    decorationsRef.current ??= editor.createDecorationsCollection()
    decorationsRef.current.set(lineChanges?.ok ? markerDecorations(lineChanges, model.getLineCount()) : [])
  }, [lineChanges, uriKey, contentReady, reloadToken])

  // Live reload: the view state is restored so that scroll and selection survive.
  useEffect(() => {
    if (reloadToken <= 0) return
    const editor = editorRef.current
    if (!editor || content === undefined) return
    const model = editor.getModel()
    if (!model) return
    if (model.getValue() === content) return
    const viewState = editor.saveViewState()
    model.setValue(content)
    if (viewState) editor.restoreViewState(viewState)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reloadToken])

  return (
    <div className="cfab-code-viewer">
      {!hasFile ? (
        <EmptyState icon={FileQuestion} message="No file open" hint="Open a file from the code-navigator." />
      ) : !isLoading && !exists ? (
        <EmptyState icon={FileQuestion} message="File not found" hint={ref ? `${relPath} at ${shortRef(ref)}` : relPath} />
      ) : unviewable ? (
        <EmptyState
          icon={FileQuestion}
          message={binary ? 'Binary file' : 'File too large to show'}
          hint={ref ? `${relPath} at ${shortRef(ref)}` : relPath}
        />
      ) : (
        <ViewerHeader
          relPath={relPath ?? ''}
          languageLabel={languageLabel}
          pulseKey={reloadToken}
          refLabel={ref ? shortRef(ref) : undefined}
          onRevealPath={root ? (path) => revealInNavigator(root, projectId, path) : undefined}
        />
      )}
      <div
        ref={containerRef}
        className="cfab-code-viewer__editor"
        style={{ display: showEditor ? undefined : 'none' }}
      />
    </div>
  )
}

export default CodeViewer
