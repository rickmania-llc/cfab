// CodeViewer -- the read-only Monaco document panel, showing a file from disk or as of a git ref. The model is
// fetched with `getModel` before `createModel`, since `createModel` throws on a duplicate URI (a StrictMode
// remount hits that), and the language is inferred from the path's extension. A live reload mutates the same model
// in place, keeping scroll and selection, rather than recreating it.
import { useEffect, useRef, useState } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import { FileQuestion } from 'lucide-react'
import type { GitLineChangeResult } from '../../shared/types/git'
// The narrower `editor.api` entry (not the bare `monaco-editor` package
// specifier) -- see `monacoEnv.ts`'s own doc comment for why: the bare
// specifier resolves to `editor.main.js`, which pulls in four heavy
// worker-backed language services this feature deliberately excludes.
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

/** The Monaco-inferred language's own display name (e.g. `'typescript'` -> `'TypeScript'`), read off `getLanguages()`'s own alias list rather than a hand-rolled id->label dictionary. */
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

  // Editor create/dispose -- exactly once per mount instance (idempotent
  // under StrictMode #866). The container div is ALWAYS rendered (see the
  // JSX below, which only toggles its visibility) so this effect's `ref`
  // resolves regardless of whether a file is currently open.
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

  // Re-layout on visibility regain (D:7 `renderer:'always'` policy, R2) --
  // `code-viewer` is in `ALWAYS_RENDER_PANEL_NAMES`, so Dockview never
  // strips this panel's DOM to 0px while hidden, but it also never calls
  // `.layout()` for us -- that is this panel's own job on every visibility
  // regain (a backgrounded-then-refocused tab, an edge-dock collapse/
  // expand cycle).
  useEffect(() => {
    const disposable = registerRefitOnVisible(api, () => editorRef.current?.layout())
    return () => disposable.dispose()
  }, [api])

  // Model create/reuse -- keyed on `absolutePath` (the file's own identity)
  // and on the first content arrival (`contentReady`; the async read always
  // lands after mount), NOT on `content`. `getModel` before `createModel`: reopening
  // the same file never throws a duplicate-URI error, incl. under
  // StrictMode's mount/cleanup/remount double-invoke (a fast remount may
  // find the previous instance's model already disposed -- and correctly
  // recreates -- or, if a stale async .then() from a first pass lands after
  // a second pass already created one, correctly reuses it instead of
  // throwing).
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
      // Only the effect invocation that actually CREATED the model disposes
      // it -- an invocation that merely reused an already-live model (e.g.
      // the second half of a StrictMode double-invoke) leaves disposal to
      // whichever invocation owns it, avoiding a double-dispose race.
      if (createdHere) ownedModel.dispose()
    }
    // Deliberately excludes `content` -- see the live-reload effect below,
    // which mutates this SAME model in place instead of re-running this one
    // (RD R2: "mutate in place, never recreate the editor").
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

  // Live reload (RD R2): `useCodeFile`'s `reloadToken` increments on every
  // re-read AFTER the first (the file's own `file:{path}` topic, or the
  // global `store:reloaded` branch-switch reset) -- apply
  // `saveViewState -> setValue -> restoreViewState` so scroll/selection
  // survive; never recreate the editor or the model.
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
