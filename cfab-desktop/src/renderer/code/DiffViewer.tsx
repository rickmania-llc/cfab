// DiffViewer -- the `diff-viewer` panel: a GitLab-style review of a factory DIFF.md or of a live git compare, with a
// file tree on the left and every changed file stacked on the right, each collapsible and markable as viewed.
import { useCallback, useMemo, useRef, useState } from 'react'
import type { IDockviewPanelProps } from 'dockview-react'
import { FileCode, FileQuestion } from 'lucide-react'
import { EmptyState, MarkdownSkeleton } from '../components/shared'
import { isGitDiffParams, useDiffSource } from './hooks/useDiffSource'
import { DiffHeader, type DiffViewMode } from './DiffHeader'
import { DiffFileTree } from './DiffFileTree'
import { DiffFileSection } from './DiffFileSection'
import { buildTree, lineCount, treeOrder, type PatchFile } from './patch'
import './code.css'

/** Panel identity: a run's DIFF.md and that run, or a live git compare; everything else is re-read on restore. */
export interface DiffViewerPanelParams {
  diffArtifactPath?: string
  runRef?: string
  source?: 'git'
  root?: string
  projectId?: string
  base?: string
  head?: string
}

const VIEW_MODE_KEY = 'cfab-desktop-diff-view'
const TREE_KEY = 'cfab-desktop-diff-tree'
const VIEWED_KEY_PREFIX = 'cfab-desktop-diff-viewed:'
/** Files longer than this start collapsed, as GitLab does, so one huge file can't bury the rest. */
const LARGE_FILE_LINES = 1500

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    /* persistence is best-effort */
  }
}

function loadViewed(key: string | undefined): Set<string> {
  if (!key) return new Set()
  try {
    const stored: unknown = JSON.parse(readStorage(VIEWED_KEY_PREFIX + key) ?? '[]')
    return new Set(Array.isArray(stored) ? stored.filter((entry): entry is string => typeof entry === 'string') : [])
  } catch {
    return new Set()
  }
}

export function DiffViewer({ params }: IDockviewPanelProps<DiffViewerPanelParams>) {
  const source = useDiffSource(params)
  const { patch, isLoading, viewedKey } = source
  const [viewMode, setViewMode] = useState<DiffViewMode>(() => (readStorage(VIEW_MODE_KEY) === 'unified' ? 'unified' : 'split'))
  const [treeVisible, setTreeVisible] = useState(() => readStorage(TREE_KEY) !== 'hidden')
  // Stored marks load once the source's key is known; a toggle is kept against the key it was made under.
  const storedViewed = useMemo(() => loadViewed(viewedKey), [viewedKey])
  const [viewedEdit, setViewedEdit] = useState<{ key: string | undefined; paths: ReadonlySet<string> } | null>(null)
  const viewed = viewedEdit && viewedEdit.key === viewedKey ? viewedEdit.paths : storedViewed
  // An explicit open/closed choice per file; without one a file is collapsed when viewed or large.
  const [collapseOverride, setCollapseOverride] = useState<ReadonlyMap<string, boolean>>(() => new Map())
  const [filter, setFilter] = useState('')
  const [activePath, setActivePath] = useState<string | null>(null)
  const bodyRef = useRef<HTMLDivElement | null>(null)
  const sectionRefs = useRef(new Map<string, HTMLElement>())
  const scrollFrame = useRef<number | null>(null)

  const allFiles = useMemo(() => treeOrder(buildTree(patch?.files ?? [])), [patch])
  const filteredFiles = useMemo(() => {
    const needle = filter.trim().toLowerCase()
    return needle ? allFiles.filter((file) => file.path.toLowerCase().includes(needle)) : allFiles
  }, [allFiles, filter])
  const tree = useMemo(() => buildTree(filteredFiles), [filteredFiles])
  const totals = useMemo(
    () => allFiles.reduce((sum, file) => ({ additions: sum.additions + file.additions, deletions: sum.deletions + file.deletions }), { additions: 0, deletions: 0 }),
    [allFiles]
  )
  const viewedCount = allFiles.filter((file) => viewed.has(file.path)).length

  function isCollapsed(file: PatchFile): boolean {
    return collapseOverride.get(file.path) ?? (viewed.has(file.path) || lineCount(file) > LARGE_FILE_LINES)
  }

  function setOverride(paths: readonly string[], collapsed: boolean | null): void {
    setCollapseOverride((prev) => {
      const next = new Map(prev)
      for (const path of paths) {
        if (collapsed === null) next.delete(path)
        else next.set(path, collapsed)
      }
      return next
    })
  }

  function toggleViewed(path: string): void {
    const nowViewed = !viewed.has(path)
    const next = new Set(viewed)
    if (nowViewed) next.add(path)
    else next.delete(path)
    setViewedEdit({ key: viewedKey, paths: next })
    if (viewedKey) writeStorage(VIEWED_KEY_PREFIX + viewedKey, JSON.stringify([...next]))
    // Marking a file viewed folds it away; un-marking opens it back up.
    setOverride([path], nowViewed ? null : false)
  }

  function toggleViewMode(): void {
    const next: DiffViewMode = viewMode === 'split' ? 'unified' : 'split'
    setViewMode(next)
    writeStorage(VIEW_MODE_KEY, next)
  }

  function toggleTree(): void {
    setTreeVisible(!treeVisible)
    writeStorage(TREE_KEY, treeVisible ? 'hidden' : 'shown')
  }

  function jumpTo(path: string): void {
    setOverride([path], false)
    setActivePath(path)
    // The section may only now be expanding, so scroll after the next paint.
    requestAnimationFrame(() => {
      const body = bodyRef.current
      const section = sectionRefs.current.get(path)
      if (body && section) body.scrollTop = section.offsetTop
    })
  }

  // The tree highlights the file whose header was last scrolled past.
  const handleScroll = useCallback(() => {
    if (scrollFrame.current !== null) return
    scrollFrame.current = requestAnimationFrame(() => {
      scrollFrame.current = null
      const body = bodyRef.current
      if (!body) return
      let current: string | null = null
      let currentTop = -Infinity
      for (const [path, section] of sectionRefs.current) {
        if (section.offsetTop <= body.scrollTop + 8 && section.offsetTop > currentTop) {
          current = path
          currentTop = section.offsetTop
        }
      }
      setActivePath(current)
    })
  }, [])

  function sectionRef(path: string) {
    return (element: HTMLElement | null) => {
      if (element) sectionRefs.current.set(path, element)
      else sectionRefs.current.delete(path)
    }
  }

  if (!params.diffArtifactPath && !isGitDiffParams(params)) {
    return <EmptyState icon={FileCode} message="No diff open" hint="Open a diff from a factory run or report." />
  }
  if (isLoading && !patch) return <MarkdownSkeleton />
  if (!patch || allFiles.length === 0) {
    return (
      <EmptyState
        icon={FileQuestion}
        message={patch?.degraded ? 'Diff unavailable' : 'No changes to show'}
        hint={patch?.degraded ? (source.error ?? 'Could not read or parse this artifact.') : undefined}
      />
    )
  }

  return (
    <div className="cfab-diff-viewer">
      <DiffHeader
        label={source.label}
        runRef={source.runRef}
        range={source.range}
        truncated={source.truncated}
        fileCount={allFiles.length}
        additions={totals.additions}
        deletions={totals.deletions}
        viewedCount={viewedCount}
        viewMode={viewMode}
        onToggleViewMode={toggleViewMode}
        treeVisible={treeVisible}
        onToggleTree={toggleTree}
        onCollapseAll={() => setOverride(allFiles.map((file) => file.path), true)}
        onExpandAll={() => setOverride(allFiles.map((file) => file.path), false)}
        degraded={patch.degraded}
      />
      <div className="cfab-diff-viewer__main">
        {treeVisible && (
          <DiffFileTree
            nodes={tree}
            filter={filter}
            onFilterChange={setFilter}
            activePath={activePath}
            viewed={viewed}
            onSelect={jumpTo}
          />
        )}
        <div ref={bodyRef} className="cfab-diff-viewer__body" onScroll={handleScroll}>
          <div className="cfab-diff-viewer__files">
            {filteredFiles.map((file) => (
              <DiffFileSection
                key={file.path}
                ref={sectionRef(file.path)}
                file={file}
                viewMode={viewMode}
                collapsed={isCollapsed(file)}
                viewed={viewed.has(file.path)}
                onToggleCollapsed={() => setOverride([file.path], !isCollapsed(file))}
                onToggleViewed={() => toggleViewed(file.path)}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

export default DiffViewer
