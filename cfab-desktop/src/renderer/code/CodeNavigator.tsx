// CodeNavigator -- the Code section's left-dock navigator: pick a project source root, then browse its tree.
// For a git repository it shows the live checked-out branch and colours the tree with working-tree status, or, in
// browse and compare mode, shows another branch's tree read from git, coloured with what that branch changed.
// The selection lives in `gitViewStore`, so it survives switching sections.
import { useEffect, useMemo, useState } from 'react'
import { ChevronLeft, FileClock, FolderTree, FolderX, GitBranch, ListFilter, RefreshCw } from 'lucide-react'
import type { SourceEntry } from '../../shared/types/code'
import { NOT_INDEXED_PROJECT_HINT } from '../../shared/projectIndexState'
import type { GitChangeList, GitFileChange, GitRepoInfo } from '../../shared/types/git'
import type { OpenDocumentOptions } from '../workbench/centerDocument'
import { useProjects } from '../knowledge/hooks/useKnowledge'
import { CardSkeleton, EmptyState, SearchField, toast, toastCliError, type ContextMenuItem } from '../components/shared'
import { cx } from '../components/shared/classNames'
import { useWorkbenchStore } from '../workbench/workbenchStore'
import { centerGroupId, openDocument } from '../workbench/openDocument'
import { isAlwaysRenderPanel } from '../workbench/panelRegistry'
import { RootPicker } from './RootPicker'
import { FileTree } from './FileTree'
import { joinSourcePath } from './sourcePath'
import type { GitBranchesPanelParams } from './GitBranchesPanel'
import { codeViewerDocument, gitFileDiffDocument, gitReviewDocument, shortRef } from './codeDocuments'
import { GitModeBanner } from './GitModeBanner'
import { QuickOpen } from './QuickOpen'
import { useGitViewStore } from './gitViewStore'
import { useGitChanges, useGitRepo } from './hooks/useGit'
import './code.css'

function toMessage(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

function headLabel(info: Extract<GitRepoInfo, { kind: 'repo' }>): string {
  const { head } = info
  if (head.detached) return head.oid ? `detached @${head.oid.slice(0, 7)}` : 'detached'
  if (head.unborn) return `${head.branch} (no commits)`
  return head.branch ?? 'HEAD'
}

interface GitRowProps {
  info: GitRepoInfo | undefined
  changes: GitChangeList | undefined
  changedOnly: boolean
  onToggleChangedOnly: () => void
  onRefresh: () => void
  onOpenBranches: () => void
  /** Browsing a branch has no change list to narrow to. */
  canFilterChanges: boolean
}

// The checked-out branch is read live from the repository, never from the indexed `projects.json` branch.
function GitRow({ info, changes, changedOnly, onToggleChangedOnly, onRefresh, onOpenBranches, canFilterChanges }: GitRowProps) {
  if (!info || info.kind === 'not-repo' || info.kind === 'not-allowed') return null
  if (info.kind !== 'repo') {
    const message = info.kind === 'unsafe' ? 'Git refused this repository (safe.directory)' : 'Git is not available'
    return (
      <div className="cfab-code-navigator__git-row cfab-code-navigator__git-row--muted" title={info.reason}>
        {message}
      </div>
    )
  }
  const count = changes?.ok ? changes.changes.length : 0
  const failed = changes !== undefined && !changes.ok
  const where = info.isLinkedWorktree ? `${info.toplevel} (linked worktree)` : info.toplevel
  return (
    <div className="cfab-code-navigator__git-row">
      <button
        type="button"
        className="cfab-code-navigator__head"
        title={`Checked out in ${where} — open branches`}
        onClick={onOpenBranches}
      >
        <GitBranch size={13} aria-hidden="true" />
        <span className="cfab-code-navigator__head-name">{headLabel(info)}</span>
      </button>
      {failed && (
        <span className="cfab-code-navigator__git-error" title={`git status failed: ${changes?.error ?? 'unknown error'}`}>
          status unavailable
        </span>
      )}
      {count > 0 && (
        <span
          className="cfab-code-navigator__change-count"
          title={changes?.truncated ? `Showing the first ${count} changes` : `${count} changed file${count === 1 ? '' : 's'}`}
        >
          {count}
          {changes?.truncated ? '+' : ''}
        </span>
      )}
      <div className="cfab-navigator-header__toolbar">
        {canFilterChanges && (
        <button
          type="button"
          className={cx(changedOnly && 'cfab-code-navigator__toggle--on')}
          aria-pressed={changedOnly}
          title={changedOnly ? 'Show all files' : 'Show changed files only'}
          aria-label="Show changed files only"
          onClick={onToggleChangedOnly}
        >
          <ListFilter size={14} />
        </button>
        )}
        <button type="button" title="Refresh git status" aria-label="Refresh git status" onClick={onRefresh}>
          <RefreshCw size={14} />
        </button>
      </div>
    </div>
  )
}

export function CodeNavigator() {
  const { data, isLoading } = useProjects()
  const projects = data?.projects ?? []

  const selectedProjectId = useGitViewStore((state) => state.projectId)
  const resolution = useGitViewStore((state) => state.resolution)
  const isResolving = useGitViewStore((state) => state.isResolving)
  const mode = useGitViewStore((state) => state.mode)
  const changedOnly = useGitViewStore((state) => state.changedOnly)
  const selectProject = useGitViewStore((state) => state.selectProject)
  const setChangedOnly = useGitViewStore((state) => state.setChangedOnly)
  const setMode = useGitViewStore((state) => state.setMode)
  const revealRequest = useGitViewStore((state) => state.revealRequest)
  const requestReveal = useGitViewStore((state) => state.requestReveal)
  const [filter, setFilter] = useState('')
  const root = resolution?.exists && resolution.path ? resolution.path : undefined
  const repo = useGitRepo(selectedProjectId, root)
  const isRepo = repo.data?.kind === 'repo'
  const changes = useGitChanges(selectedProjectId, root, mode, isRepo)
  const changesFailed = changes.data !== undefined && !changes.data.ok
  const listingRef = mode.kind === 'browse' ? mode.ref : mode.kind === 'compare' ? mode.head : undefined
  const changeList = isRepo && mode.kind !== 'browse' && changes.data?.ok ? changes.data.changes : undefined
  const changeByPath = useMemo(
    () => new Map<string, GitFileChange>((changeList ?? []).map((change) => [change.path, change])),
    [changeList]
  )
  const toplevel = repo.data?.kind === 'repo' ? repo.data.toplevel : undefined
  const api = useWorkbenchStore((state) => state.dockviewApi)
  const pendingCodeRoot = useWorkbenchStore((state) => state.pendingCodeRoot)
  const setPendingCodeRoot = useWorkbenchStore((state) => state.setPendingCodeRoot)

  // The tree follows the active tab, as an editor's explorer does, for code and diff tabs of this root.
  useEffect(() => {
    if (!api || !root) return undefined
    const disposable = api.onDidActivePanelChange(({ panel }) => {
      if (!panel) return
      const component = panel.view.contentComponent
      const panelParams = panel.params as { root?: string; relPath?: string } | undefined
      if ((component === 'code-viewer' || component === 'git-file-diff') && panelParams?.root === root && panelParams.relPath) {
        requestReveal(panelParams.relPath)
      }
    })
    return () => disposable.dispose()
  }, [api, root, requestReveal])

  // A one-shot hand-off from "Open source" elsewhere in the app, consumed once and cleared.
  useEffect(() => {
    if (!pendingCodeRoot) return
    handleSelectRoot(pendingCodeRoot)
    setPendingCodeRoot(null)
  }, [pendingCodeRoot, setPendingCodeRoot])

  function handleSelectRoot(projectId: string): void {
    setFilter('')
    selectProject(projectId)
  }

  function handleChangeRoot(): void {
    selectProject(undefined)
    setFilter('')
  }

  // What a click opens depends on the mode: a compare opens changed files as diffs, a branch is read from git, and
  // a file deleted from the working tree opens as last committed.
  function documentFor(relPath: string): OpenDocumentOptions<object> | null {
    if (!root || !selectedProjectId) return null
    const change = changeByPath.get(relPath)
    if (mode.kind === 'compare') {
      if (change) {
        return gitFileDiffDocument({
          root,
          projectId: selectedProjectId,
          base: mode.base,
          head: mode.head,
          relPath,
          ...(change.oldPath ? { oldRelPath: change.oldPath } : {})
        })
      }
      return codeViewerDocument(root, relPath, { ref: mode.head, base: mode.base, projectId: selectedProjectId })
    }
    if (mode.kind === 'browse') return codeViewerDocument(root, relPath, { ref: mode.ref, projectId: selectedProjectId })
    if (change?.code === 'D') return codeViewerDocument(root, relPath, { ref: 'HEAD', projectId: selectedProjectId })
    return codeViewerDocument(root, relPath, { projectId: selectedProjectId })
  }

  function handleOpen(relPath: string): void {
    const doc = documentFor(relPath)
    if (api && doc) openDocument(api, doc)
  }

  // A split beside the current document; `openDocument` always targets the single center group, so this places
  // the panel itself, reusing an already-open tab by id.
  function handleOpenToSide(relPath: string): void {
    const doc = documentFor(relPath)
    if (!api || !doc) return
    const existing = api.getPanel(doc.id)
    if (existing) {
      existing.api.setActive()
      return
    }
    const referenceGroup = centerGroupId(api)
    api.addPanel({
      id: doc.id,
      component: doc.component,
      params: doc.params,
      title: doc.title,
      ...(isAlwaysRenderPanel(doc.component) ? { renderer: 'always' as const } : {}),
      position: referenceGroup ? { referenceGroup, direction: 'right' } : { direction: 'right' }
    })
  }

  // The other side of a change, read from git: HEAD for a working-tree change, the fork point for a compare.
  function extraMenuItems(entry: SourceEntry): ContextMenuItem[] {
    if (!api || !root || !selectedProjectId) return []
    const change = changeByPath.get(entry.path)
    if (mode.kind === 'worktree' && change && change.code !== 'U' && change.code !== 'A') {
      const doc = codeViewerDocument(root, change.oldPath ?? entry.path, { ref: 'HEAD', projectId: selectedProjectId })
      return [{ label: 'Open at HEAD', icon: FileClock, action: () => openDocument(api, doc) }]
    }
    if (mode.kind === 'compare' && change?.code !== 'A') {
      const at = changes.data?.mergeBase ?? mode.base
      const doc = codeViewerDocument(root, change?.oldPath ?? entry.path, { ref: at, projectId: selectedProjectId })
      return [{ label: `Open at base (${shortRef(at)})`, icon: FileClock, action: () => openDocument(api, doc) }]
    }
    return []
  }

  function handleReviewAll(): void {
    if (api && root && selectedProjectId && mode.kind === 'compare') {
      openDocument(api, gitReviewDocument(root, selectedProjectId, mode.base, mode.head))
    }
  }

  function handleOpenBranches(): void {
    if (!api || !root || !selectedProjectId) return
    const name = projects.find((project) => project.id === selectedProjectId)?.display_name ?? selectedProjectId
    const params: GitBranchesPanelParams = { root, projectId: selectedProjectId }
    openDocument(api, { id: `git-branches:${root}`, component: 'git-branches', params, title: `Branches · ${name}` })
  }

  async function handleCopyPath(relPath: string): Promise<void> {
    if (!resolution?.path) return
    const absolutePath = joinSourcePath(resolution.path, relPath)
    try {
      await navigator.clipboard.writeText(absolutePath)
      toast(`Copied — ${absolutePath}`)
    } catch (err) {
      toastCliError({ message: toMessage(err) })
    }
  }

  const selectedProject = projects.find((project) => project.id === selectedProjectId)

  return (
    <div className="cfab-code-navigator">
      {resolution?.exists && (
        <div className="cfab-navigator-header">
          <div className="cfab-navigator-header__row">
            <button
              type="button"
              className="cfab-code-navigator__change-root"
              title="Choose a different source root"
              onClick={handleChangeRoot}
            >
              <ChevronLeft size={14} />
              <span>{selectedProject?.display_name ?? selectedProjectId}</span>
            </button>
          </div>
          <GitRow
            info={repo.data}
            changes={mode.kind === 'worktree' ? changes.data : undefined}
            changedOnly={changedOnly}
            onToggleChangedOnly={() => setChangedOnly(!changedOnly)}
            onRefresh={() => {
              repo.refetch()
              changes.refetch()
            }}
            onOpenBranches={handleOpenBranches}
            canFilterChanges={mode.kind !== 'browse'}
          />
          {isRepo && root && selectedProjectId && mode.kind !== 'worktree' && (
            <GitModeBanner
              mode={mode}
              projectId={selectedProjectId}
              root={root}
              toplevel={toplevel}
              changes={changes.data}
              onChangeBase={(base) => mode.kind === 'compare' && setMode({ kind: 'compare', base, head: mode.head })}
              onReviewAll={handleReviewAll}
              onExit={() => setMode({ kind: 'worktree' })}
            />
          )}
          <SearchField
            value={filter}
            onChange={setFilter}
            placeholder={changedOnly && isRepo ? 'Filter changed files…' : 'Filter files…'}
            ariaLabel="Filter files"
          />
        </div>
      )}
      <div className="cfab-code-navigator__body">
        {!selectedProjectId ? (
          isLoading && projects.length === 0 ? (
            <CardSkeleton count={2} />
          ) : projects.length === 0 ? (
            <EmptyState
              icon={FolderTree}
              message="No project source roots"
              hint={NOT_INDEXED_PROJECT_HINT}
            />
          ) : (
            <>
              <p className="cfab-code-navigator__prompt">Select a project source root</p>
              <RootPicker projects={projects} selectedProjectId={selectedProjectId} onSelect={handleSelectRoot} />
            </>
          )
        ) : isResolving && !resolution ? (
          <div className="cfab-file-tree__loading cfab-file-tree__loading--root">Resolving…</div>
        ) : !resolution?.exists || !resolution.path ? (
          <EmptyState
            icon={FolderX}
            message="Source root not found"
            hint={
              resolution?.source === 'unresolved'
                ? 'Not found locally -- set Project roots in Settings or use Locate… on the project page.'
                : 'It may have moved or been removed on disk.'
            }
          />
        ) : (
          <FileTree
            root={resolution.path}
            projectId={selectedProjectId}
            filter={filter}
            key={`${root}@${listingRef ?? ''}`}
            changes={changeList}
            changedOnly={changedOnly && isRepo && !changesFailed && mode.kind !== 'browse'}
            listingRef={listingRef}
            unreadableMessage={listingRef ? `Nothing at this root on ${shortRef(listingRef)} — it may have been deleted` : undefined}
            extraMenuItems={extraMenuItems}
            revealRequest={revealRequest}
            onOpen={handleOpen}
            onOpenToSide={handleOpenToSide}
            onCopyPath={handleCopyPath}
          />
        )}
      </div>
      {isRepo && root && selectedProjectId && (
        <QuickOpen
          projectId={selectedProjectId}
          root={root}
          listingRef={listingRef}
          onOpen={(relPath, toSide) => (toSide ? handleOpenToSide(relPath) : handleOpen(relPath))}
        />
      )}
    </div>
  )
}

export default CodeNavigator
