// FileTree -- the code navigator's tree over a source root, listed lazily one folder at a time, since a repo can be
// huge. With a git change list it colours rows VS Code-style (a letter badge per file, a dot on folders holding
// changes, deleted files struck through), and "Changed only" swaps the listing for a tree of just the changed files,
// expanded and with single-folder chains compacted. A click opens a file or toggles a folder.
import { useEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react'
import { ChevronDown, ChevronRight, Copy, ExternalLink, File, FileText, Folder } from 'lucide-react'
import type { SourceEntry } from '../../shared/types/code'
import type { GitFileChange } from '../../shared/types/git'
import { cx } from '../components/shared/classNames'
import { ContextMenu, EmptyState, type ContextMenuItem } from '../components/shared'
import { useSourceTree } from './hooks/useSourceTree'
import {
  buildChangeIndex,
  CHANGE_LABELS,
  changedTreeNodes,
  compactChain,
  decorationFor,
  withGhosts,
  type ChangeIndex,
  type Decoration
} from './gitDecorations'
import './code.css'

export interface FileTreeProps {
  root: string
  projectId: string
  filter: string
  /** The git change list to decorate rows with; omitted outside a repository. */
  changes?: readonly GitFileChange[]
  /** Show only changed files, every folder above them expanded. */
  changedOnly?: boolean
  /** List the tree as of this git ref instead of the disk. */
  listingRef?: string
  /** Shown when the root cannot be listed, e.g. a ref with no files at this root. */
  unreadableMessage?: string
  /** Mode-specific context-menu items, such as opening a file at another ref. */
  extraMenuItems?: (entry: SourceEntry) => ContextMenuItem[]
  /** Expand to, select and scroll to a path; a new nonce repeats the same path. */
  revealRequest?: { relPath: string; nonce: number } | null
  onOpen: (relPath: string) => void
  onOpenToSide: (relPath: string) => void
  onCopyPath: (relPath: string) => void
}

interface RowContextMenuState {
  x: number
  y: number
  entry: SourceEntry
}

/** What a row needs from whichever listing is showing, lazy or changed-only. */
interface TreeView {
  childrenOf: (path: string) => SourceEntry[] | undefined
  isExpanded: (path: string) => boolean
  isLoading: (path: string) => boolean
  decoration: (entry: SourceEntry) => Decoration | null
  display: (entry: SourceEntry) => { label: string; tail: SourceEntry }
}

function filterEntries(entries: readonly SourceEntry[], filter: string): SourceEntry[] {
  if (!filter) return [...entries]
  const needle = filter.toLowerCase()
  return entries.filter((entry) => entry.name.toLowerCase().includes(needle))
}

function rowTitle(entry: SourceEntry, decoration: Decoration | null): string | undefined {
  if (!decoration) return undefined
  if (decoration.count !== undefined) return `${decoration.count} changed file${decoration.count === 1 ? '' : 's'}`
  const label = CHANGE_LABELS[decoration.code]
  return decoration.oldPath ? `${label} from ${decoration.oldPath}` : `${label} — ${entry.path}`
}

function GitMark({ decoration }: { decoration: Decoration }) {
  const codeClass = `cfab-git--${decoration.code}`
  if (decoration.count !== undefined) {
    const label = `${decoration.count} changed file${decoration.count === 1 ? '' : 's'}`
    return (
      <span className={cx('cfab-file-tree__git-dot', codeClass)} aria-label={label}>
        ●
      </span>
    )
  }
  return (
    <span className={cx('cfab-file-tree__git-badge', codeClass)} aria-label={CHANGE_LABELS[decoration.code]}>
      {decoration.code}
    </span>
  )
}

interface FileTreeRowProps {
  entry: SourceEntry
  depth: number
  view: TreeView
  selectedPath: string | undefined
  onToggleExpand: (entry: SourceEntry) => void
  onSelect: (entry: SourceEntry) => void
  onContextMenu: (event: ReactMouseEvent, entry: SourceEntry) => void
}

function FileTreeRow({ entry, depth, view, selectedPath, onToggleExpand, onSelect, onContextMenu }: FileTreeRowProps) {
  const { label, tail } = view.display(entry)
  const isExpanded = tail.isDirectory && view.isExpanded(tail.path)
  const children = tail.isDirectory ? view.childrenOf(tail.path) : undefined
  const decoration = view.decoration(tail)
  const isDeleted = decoration?.code === 'D' && decoration.count === undefined

  function handleClick(): void {
    onSelect(tail)
    if (tail.isDirectory) onToggleExpand(tail)
  }

  return (
    <div className="cfab-file-tree__node">
      <button
        type="button"
        className={cx('cfab-file-tree__row', tail.path === selectedPath && 'cfab-file-tree__row--selected')}
        data-path={tail.path}
        style={{ paddingLeft: 8 + depth * 14 }}
        title={rowTitle(tail, decoration)}
        onClick={handleClick}
        onContextMenu={(event) => onContextMenu(event, tail)}
      >
        {tail.isDirectory ? (
          isExpanded ? (
            <ChevronDown size={12} className="cfab-file-tree__chevron" />
          ) : (
            <ChevronRight size={12} className="cfab-file-tree__chevron" />
          )
        ) : (
          <span className="cfab-file-tree__chevron-spacer" />
        )}
        {tail.isDirectory ? <Folder size={13} aria-hidden="true" /> : <File size={13} aria-hidden="true" />}
        <span
          className={cx(
            'cfab-file-tree__name',
            decoration && `cfab-git--${decoration.code}`,
            isDeleted && 'cfab-file-tree__name--deleted'
          )}
        >
          {label}
        </span>
        {decoration && <GitMark decoration={decoration} />}
      </button>
      {isExpanded &&
        (view.isLoading(tail.path) && !children ? (
          <div className="cfab-file-tree__loading" style={{ paddingLeft: 8 + (depth + 1) * 14 }}>
            Loading…
          </div>
        ) : (
          (children ?? []).map((child) => (
            <FileTreeRow
              key={child.path}
              entry={child}
              depth={depth + 1}
              view={view}
              selectedPath={selectedPath}
              onToggleExpand={onToggleExpand}
              onSelect={onSelect}
              onContextMenu={onContextMenu}
            />
          ))
        ))}
    </div>
  )
}

function buildContextMenuItems(
  entry: SourceEntry,
  handlers: Pick<FileTreeProps, 'onOpen' | 'onOpenToSide' | 'onCopyPath' | 'extraMenuItems'>
): ContextMenuItem[] {
  const items: ContextMenuItem[] = []
  if (!entry.isDirectory) {
    items.push({ label: 'Open', icon: FileText, action: () => handlers.onOpen(entry.path) })
    items.push({ label: 'Open to side', icon: ExternalLink, action: () => handlers.onOpenToSide(entry.path) })
    items.push(...(handlers.extraMenuItems?.(entry) ?? []))
  }
  items.push({ label: 'Copy path', icon: Copy, action: () => handlers.onCopyPath(entry.path) })
  return items
}

function lazyView(
  nodes: ReadonlyMap<string, SourceEntry[]>,
  loadingPaths: ReadonlySet<string>,
  expanded: ReadonlySet<string>,
  index: ChangeIndex | undefined,
  filter: string
): TreeView {
  return {
    childrenOf: (path) => {
      const listed = nodes.get(path) ?? (index?.ghostDirs.has(path) && !loadingPaths.has(path) ? [] : undefined)
      return listed ? filterEntries(withGhosts(listed, path, index), filter) : undefined
    },
    isExpanded: (path) => expanded.has(path),
    isLoading: (path) => loadingPaths.has(path),
    decoration: (entry) => (index ? decorationFor(index, entry.path, entry.isDirectory) : null),
    display: (entry) => ({ label: entry.name, tail: entry })
  }
}

// Changed folders start expanded and track what the user collapsed; untracked folders are not in the change list,
// so their contents still come from the lazy listing.
function changedView(
  changed: ReadonlyMap<string, SourceEntry[]>,
  nodes: ReadonlyMap<string, SourceEntry[]>,
  loadingPaths: ReadonlySet<string>,
  expanded: ReadonlySet<string>,
  collapsed: ReadonlySet<string>,
  index: ChangeIndex
): TreeView {
  return {
    childrenOf: (path) => changed.get(path) ?? nodes.get(path),
    isExpanded: (path) => (changed.has(path) ? !collapsed.has(path) : expanded.has(path)),
    isLoading: (path) => loadingPaths.has(path),
    decoration: (entry) => decorationFor(index, entry.path, entry.isDirectory),
    display: (entry) => (entry.isDirectory ? compactChain(entry, changed) : { label: entry.name, tail: entry })
  }
}

export function FileTree({
  root,
  projectId,
  filter,
  changes,
  changedOnly = false,
  listingRef,
  unreadableMessage,
  extraMenuItems,
  revealRequest,
  onOpen,
  onOpenToSide,
  onCopyPath
}: FileTreeProps) {
  const { nodes, loadingPaths, listDir } = useSourceTree(root, projectId, listingRef)
  const [expanded, setExpanded] = useState<Set<string>>(new Set())
  const [collapsedChanged, setCollapsedChanged] = useState<Set<string>>(new Set())
  const [selectedPath, setSelectedPath] = useState<string | undefined>(undefined)
  const [contextMenu, setContextMenu] = useState<RowContextMenuState | null>(null)

  const index = useMemo(() => (changes ? buildChangeIndex(changes) : undefined), [changes])
  const changed = useMemo(
    () => (changedOnly && changes ? changedTreeNodes(changes, filter) : undefined),
    [changedOnly, changes, filter]
  )
  const view =
    changed && index
      ? changedView(changed, nodes, loadingPaths, expanded, collapsedChanged, index)
      : lazyView(nodes, loadingPaths, expanded, index, filter)

  const treeRef = useRef<HTMLDivElement | null>(null)

  // A reveal is a one-off command from outside the tree, applied once per nonce; the row may only render after its
  // ancestors' listings land, so the scroll waits for it.
  useEffect(() => {
    if (!revealRequest) return undefined
    const { relPath } = revealRequest
    const ancestors: string[] = []
    for (let slash = relPath.indexOf('/'); slash !== -1; slash = relPath.indexOf('/', slash + 1)) ancestors.push(relPath.slice(0, slash))
    if (changed) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setCollapsedChanged((prev) => new Set([...prev].filter((path) => !ancestors.includes(path))))
    } else {
      setExpanded((prev) => new Set([...prev, ...ancestors]))
      for (const ancestor of ancestors) if (!nodes.has(ancestor)) listDir(ancestor)
    }
    setSelectedPath(relPath)
    let attempts = 0
    const timer = setInterval(() => {
      const row = treeRef.current?.querySelector(`[data-path="${CSS.escape(relPath)}"]`)
      attempts += 1
      if (!row && attempts < 30) return
      clearInterval(timer)
      row?.scrollIntoView({ block: 'nearest' })
    }, 100)
    return () => clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [revealRequest?.nonce])

  function toggleExpand(entry: SourceEntry): void {
    if (changed?.has(entry.path)) {
      setCollapsedChanged((prev) => {
        const next = new Set(prev)
        if (!next.delete(entry.path)) next.add(entry.path)
        return next
      })
      return
    }
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(entry.path)) {
        next.delete(entry.path)
      } else {
        next.add(entry.path)
        if (!nodes.has(entry.path)) listDir(entry.path)
      }
      return next
    })
  }

  function handleContextMenu(event: ReactMouseEvent, entry: SourceEntry): void {
    event.preventDefault()
    setContextMenu({ x: event.clientX, y: event.clientY, entry })
  }

  function handleSelect(entry: SourceEntry): void {
    setSelectedPath(entry.path)
    if (!entry.isDirectory) onOpen(entry.path)
  }

  if (changedOnly && !changed) {
    return <div className="cfab-file-tree__loading cfab-file-tree__loading--root">Loading changes…</div>
  }

  let rootEntries: SourceEntry[]
  if (changed) {
    rootEntries = changed.get('') ?? []
    if (rootEntries.length === 0) {
      return filter ? (
        <EmptyState icon={Folder} message="No matches" hint={`No changed files match "${filter}"`} />
      ) : (
        <EmptyState icon={Folder} message="No changed files" />
      )
    }
  } else {
    if (loadingPaths.has('') && !nodes.has('')) {
      return <div className="cfab-file-tree__loading cfab-file-tree__loading--root">Loading…</div>
    }
    const listed = view.childrenOf('')
    if (!listed) return <EmptyState icon={Folder} message={unreadableMessage ?? 'Could not read this source root'} />
    if (listed.length === 0) {
      return filter ? (
        <EmptyState icon={Folder} message="No matches" hint={`No files match "${filter}"`} />
      ) : (
        <EmptyState icon={Folder} message="Empty directory" />
      )
    }
    rootEntries = listed
  }

  return (
    <div className="cfab-file-tree" ref={treeRef}>
      {rootEntries.map((entry) => (
        <FileTreeRow
          key={entry.path}
          entry={entry}
          depth={0}
          view={view}
          selectedPath={selectedPath}
          onToggleExpand={toggleExpand}
          onSelect={handleSelect}
          onContextMenu={handleContextMenu}
        />
      ))}
      {contextMenu && (
        <ContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          onClose={() => setContextMenu(null)}
          items={buildContextMenuItems(contextMenu.entry, { onOpen, onOpenToSide, onCopyPath, extraMenuItems })}
        />
      )}
    </div>
  )
}

export default FileTree
