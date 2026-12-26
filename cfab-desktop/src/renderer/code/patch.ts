// Parses unified diffs -- a factory DIFF.md or live `git diff` output -- into per-file hunks, and builds the file
// tree for the diff view.

export type PatchFileStatus = 'added' | 'deleted' | 'modified' | 'renamed' | 'binary'

export interface PatchLine {
  kind: 'context' | 'add' | 'del'
  text: string
  oldNumber: number | null
  newNumber: number | null
}

export interface PatchHunk {
  header: string
  lines: PatchLine[]
}

export interface PatchFile {
  path: string
  oldPath: string | null
  status: PatchFileStatus
  additions: number
  deletions: number
  hunks: PatchHunk[]
}

export interface DiffPatch {
  run: string
  range: string
  files: PatchFile[]
  degraded: boolean
}

export interface SplitRow {
  left: PatchLine | null
  right: PatchLine | null
}

export interface TreeDir {
  kind: 'dir'
  name: string
  path: string
  children: TreeNode[]
}

export interface TreeFile {
  kind: 'file'
  name: string
  file: PatchFile
}

export type TreeNode = TreeDir | TreeFile

const HUNK_RE = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/
const GIT_HEADER_RE = /^diff --git a\/(.+?) b\/(.+)$/

function metaValue(content: string, label: string): string {
  return new RegExp(`-\\s*\\*\\*${label}:\\*\\*\\s*\`([^\`]*)\``).exec(content)?.[1]?.trim() ?? ''
}

function patchBody(content: string): { patch: string; degraded: boolean } {
  const fence = /```diff\r?\n([\s\S]*?)\r?\n```/.exec(content)
  if (fence) return { patch: fence[1], degraded: false }
  const index = content.indexOf('diff --git ')
  return index === -1 ? { patch: '', degraded: true } : { patch: content.slice(index), degraded: true }
}

function stripPrefix(raw: string): string {
  return raw.replace(/^[ab]\//, '')
}

export function parseDiffArtifact(content: string): DiffPatch {
  const { patch, degraded } = patchBody(content)
  return { run: metaValue(content, 'Run'), range: metaValue(content, 'Range'), files: parseUnifiedDiff(patch), degraded }
}

/** Hunk bodies are bounded by the header's line counts, so a body line that looks like a file header is never misread. */
export function parseUnifiedDiff(patch: string): PatchFile[] {
  const files: PatchFile[] = []
  let file: PatchFile | null = null
  let hunk: PatchHunk | null = null
  let oldLine = 0
  let newLine = 0
  let oldLeft = 0
  let newLeft = 0

  for (const line of patch.replace(/\r\n/g, '\n').split('\n')) {
    if (hunk && (oldLeft > 0 || newLeft > 0)) {
      const marker = line.charAt(0)
      if (marker === '+') {
        hunk.lines.push({ kind: 'add', text: line.slice(1), oldNumber: null, newNumber: newLine++ })
        newLeft--
        if (file) file.additions++
        continue
      }
      if (marker === '-') {
        hunk.lines.push({ kind: 'del', text: line.slice(1), oldNumber: oldLine++, newNumber: null })
        oldLeft--
        if (file) file.deletions++
        continue
      }
      if (marker === ' ' || line === '') {
        hunk.lines.push({ kind: 'context', text: line.slice(1), oldNumber: oldLine++, newNumber: newLine++ })
        oldLeft--
        newLeft--
        continue
      }
      if (marker === '\\') continue
    }
    if (line.startsWith('diff --git ')) {
      const match = GIT_HEADER_RE.exec(line)
      file = { path: match?.[2] ?? '', oldPath: match?.[1] ?? null, status: 'modified', additions: 0, deletions: 0, hunks: [] }
      files.push(file)
      hunk = null
      continue
    }
    if (!file) continue
    const hunkMatch = HUNK_RE.exec(line)
    if (hunkMatch) {
      oldLine = Number(hunkMatch[1])
      newLine = Number(hunkMatch[3])
      oldLeft = hunkMatch[2] === undefined ? 1 : Number(hunkMatch[2])
      newLeft = hunkMatch[4] === undefined ? 1 : Number(hunkMatch[4])
      hunk = { header: line, lines: [] }
      file.hunks.push(hunk)
    } else if (line.startsWith('new file mode')) {
      file.status = 'added'
      file.oldPath = null
    } else if (line.startsWith('deleted file mode')) {
      file.status = 'deleted'
    } else if (line.startsWith('rename from ')) {
      file.status = 'renamed'
      file.oldPath = line.slice('rename from '.length)
    } else if (line.startsWith('rename to ')) {
      file.status = 'renamed'
      file.path = line.slice('rename to '.length)
    } else if (line.startsWith('Binary files ')) {
      file.status = 'binary'
    } else if (line.startsWith('+++ ') && line.slice(4).trim() !== '/dev/null') {
      file.path = stripPrefix(line.slice(4).trim())
    }
  }

  return files
}

export function lineCount(file: PatchFile): number {
  return file.hunks.reduce((total, hunk) => total + hunk.lines.length, 0)
}

/** Pairs each run of deletions with the additions that follow it, the way side-by-side diffs line up a change. */
export function splitRows(lines: readonly PatchLine[]): SplitRow[] {
  const rows: SplitRow[] = []
  let dels: PatchLine[] = []
  let adds: PatchLine[] = []
  const flush = (): void => {
    for (let i = 0; i < Math.max(dels.length, adds.length); i++) {
      rows.push({ left: dels[i] ?? null, right: adds[i] ?? null })
    }
    dels = []
    adds = []
  }
  for (const line of lines) {
    if (line.kind === 'del') {
      if (adds.length > 0) flush()
      dels.push(line)
    } else if (line.kind === 'add') {
      adds.push(line)
    } else {
      flush()
      rows.push({ left: line, right: line })
    }
  }
  flush()
  return rows
}

/** The changed middle of a paired line, as [start, end) in `text`; null when the whole line changed or nothing did. */
export function changedSpan(text: string, other: string): [number, number] | null {
  let prefix = 0
  while (prefix < text.length && prefix < other.length && text[prefix] === other[prefix]) prefix++
  let suffix = 0
  while (
    suffix < text.length - prefix &&
    suffix < other.length - prefix &&
    text[text.length - 1 - suffix] === other[other.length - 1 - suffix]
  ) {
    suffix++
  }
  if (prefix + suffix === 0 || prefix === text.length - suffix) return null
  return [prefix, text.length - suffix]
}

function compact(node: TreeDir): TreeDir {
  let current = node
  while (current.children.length === 1 && current.children[0].kind === 'dir') {
    const child: TreeDir = current.children[0]
    current = { ...child, name: `${current.name}/${child.name}` }
  }
  return { ...current, children: current.children.map((child) => (child.kind === 'dir' ? compact(child) : child)) }
}

function sortNodes(nodes: TreeNode[]): TreeNode[] {
  return nodes
    .map((node) => (node.kind === 'dir' ? { ...node, children: sortNodes(node.children) } : node))
    .sort((a, b) => (a.kind === b.kind ? a.name.localeCompare(b.name) : a.kind === 'dir' ? -1 : 1))
}

/** Folders first, and a folder whose only child is a folder is shown as one `a/b` row. */
export function buildTree(files: readonly PatchFile[]): TreeNode[] {
  const root: TreeDir = { kind: 'dir', name: '', path: '', children: [] }
  for (const file of files) {
    const parts = file.path.split('/')
    let dir = root
    parts.slice(0, -1).forEach((part, index) => {
      const path = parts.slice(0, index + 1).join('/')
      let next = dir.children.find((child): child is TreeDir => child.kind === 'dir' && child.path === path)
      if (!next) {
        next = { kind: 'dir', name: part, path, children: [] }
        dir.children.push(next)
      }
      dir = next
    })
    dir.children.push({ kind: 'file', name: parts[parts.length - 1], file })
  }
  return sortNodes(root.children).map((node) => (node.kind === 'dir' ? compact(node) : node))
}

/** The files in the order the tree lists them, so the diff body reads in the same order as the tree. */
export function treeOrder(nodes: readonly TreeNode[]): PatchFile[] {
  return nodes.flatMap((node) => (node.kind === 'file' ? [node.file] : treeOrder(node.children)))
}
