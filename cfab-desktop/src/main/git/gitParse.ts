// Pure validation and parsing for the git service: no process spawning, so the harness can exercise every edge
// case directly. Paths coming out of git are repo-relative; `toRootRel` maps them onto the project root.
import { isAbsolute, relative, sep } from 'node:path'
import type { GitChangeCode, GitFileChange, GitLineChange } from '../../shared/types/git'

const HEX_OID = /^[0-9a-f]{7,64}$/i
const UNSAFE_REF_PUNCTUATION = '~^:?*[\\'
const GIT_DIR_FILES = new Set(['HEAD', 'index', 'MERGE_HEAD'])

function hasUnsafeRefChar(name: string): boolean {
  for (const char of name) {
    const code = char.charCodeAt(0)
    if (code <= 0x20 || code === 0x7f || UNSAFE_REF_PUNCTUATION.includes(char)) return true
  }
  return false
}

export function isHexOid(value: string): boolean {
  return HEX_OID.test(value)
}

// Stricter than `git check-ref-format --branch`, so nothing that could read as an option or a revision expression
// ever reaches git.
export function isSafeBranchName(name: string): boolean {
  if (!name || name.length > 255) return false
  if (name.startsWith('-') || name.startsWith('/') || name.endsWith('/') || name.endsWith('.')) return false
  if (name === '@' || name.includes('..') || name.includes('@{') || hasUnsafeRefChar(name)) return false
  return name.split('/').every((part) => part.length > 0 && !part.startsWith('.') && !part.endsWith('.lock'))
}

// A leading '-' is allowed: paths only ever follow `--` or sit inside `<rev>:<path>`.
export function isSafeRelPath(relPath: string): boolean {
  if (relPath === '') return true
  if (relPath.includes('\0') || relPath.includes('\\') || relPath.startsWith('/')) return false
  return relPath.split('/').every((segment) => segment !== '' && segment !== '.' && segment !== '..')
}

/** `prefix` is git's `--show-prefix`: empty, or a repo-relative directory with a trailing slash. */
export function toRepoPath(prefix: string, relPath: string): string {
  if (relPath === '') return prefix.replace(/\/$/, '')
  return `${prefix}${relPath}`
}

export function toRootRel(repoRel: string, prefix: string): string | null {
  if (!prefix) return repoRel
  if (!repoRel.startsWith(prefix)) return null
  const rel = repoRel.slice(prefix.length)
  return rel === '' ? null : rel
}

// The last element is either the empty string after the final NUL or, in a capped read, a partial record.
export function splitNul(text: string): string[] {
  const tokens = text.split('\0')
  tokens.pop()
  return tokens
}

function fieldsThenRest(record: string, fieldCount: number): { fields: string[]; rest: string } | null {
  const fields: string[] = []
  let cursor = 0
  for (let index = 0; index < fieldCount; index += 1) {
    const space = record.indexOf(' ', cursor)
    if (space === -1) return null
    fields.push(record.slice(cursor, space))
    cursor = space + 1
  }
  return { fields, rest: record.slice(cursor) }
}

// A rename that crosses the root's boundary is only half visible from inside it.
function pushChange(out: GitFileChange[], prefix: string, change: { path: string; oldPath?: string; code: GitChangeCode; isDir?: boolean }): void {
  const path = toRootRel(change.path, prefix)
  const oldPath = change.oldPath === undefined ? undefined : toRootRel(change.oldPath, prefix)
  if (change.code === 'R') {
    if (path !== null && oldPath) out.push({ path, oldPath, code: 'R' })
    else if (path !== null) out.push({ path, code: 'A' })
    else if (oldPath) out.push({ path: oldPath, code: 'D' })
    return
  }
  if (path === null) return
  out.push(change.isDir ? { path, code: change.code, isDir: true } : { path, code: change.code })
}

function ordinaryCode(xy: string): GitChangeCode {
  const [index, worktree] = xy
  if (index === 'D' || worktree === 'D') return 'D'
  if (index === 'A') return 'A'
  return 'M'
}

export function parseStatusV2(text: string, prefix: string): GitFileChange[] {
  const tokens = splitNul(text)
  const changes: GitFileChange[] = []
  for (let index = 0; index < tokens.length; index += 1) {
    const record = tokens[index]
    const kind = record[0]
    if (kind === '1') {
      const parsed = fieldsThenRest(record, 8)
      if (parsed) pushChange(changes, prefix, { path: parsed.rest, code: ordinaryCode(parsed.fields[1]) })
    } else if (kind === '2') {
      const parsed = fieldsThenRest(record, 9)
      const oldPath = tokens[index + 1]
      index += 1
      if (!parsed || oldPath === undefined) continue
      const isCopy = parsed.fields[1][0] === 'C'
      pushChange(changes, prefix, isCopy ? { path: parsed.rest, code: 'A' } : { path: parsed.rest, oldPath, code: 'R' })
    } else if (kind === 'u') {
      const parsed = fieldsThenRest(record, 10)
      if (parsed) pushChange(changes, prefix, { path: parsed.rest, code: 'C' })
    } else if (kind === '?') {
      const path = record.slice(2)
      const isDir = path.endsWith('/')
      pushChange(changes, prefix, { path: isDir ? path.slice(0, -1) : path, code: 'U', isDir })
    }
  }
  return changes
}

const NAME_STATUS_CODES: Record<string, GitChangeCode | undefined> = { M: 'M', T: 'M', A: 'A', D: 'D', U: 'C' }

export function parseNameStatus(text: string, prefix: string): GitFileChange[] {
  const tokens = splitNul(text)
  const changes: GitFileChange[] = []
  let index = 0
  while (index < tokens.length) {
    const status = tokens[index]
    index += 1
    if (status[0] === 'R' || status[0] === 'C') {
      const oldPath = tokens[index]
      const path = tokens[index + 1]
      index += 2
      if (oldPath === undefined || path === undefined) break
      pushChange(changes, prefix, status[0] === 'R' ? { path, oldPath, code: 'R' } : { path, code: 'A' })
      continue
    }
    const path = tokens[index]
    index += 1
    const code = NAME_STATUS_CODES[status[0]]
    if (path === undefined) break
    if (code) pushChange(changes, prefix, { path, code })
  }
  return changes
}

export interface LsTreeEntry {
  path: string
  type: 'blob' | 'tree' | 'commit'
}

export function parseLsTree(text: string, prefix: string): LsTreeEntry[] {
  const entries: LsTreeEntry[] = []
  for (const record of splitNul(text)) {
    const tab = record.indexOf('\t')
    if (tab === -1) continue
    const type = record.split(' ')[1]
    if (type !== 'blob' && type !== 'tree' && type !== 'commit') continue
    const path = toRootRel(record.slice(tab + 1), prefix)
    if (path !== null) entries.push({ path, type })
  }
  return entries
}

/** One `for-each-ref` record, fields joined by U+001F in the order `GitService` formats them. */
export interface RawBranchRecord {
  name: string
  oid: string
  isHead: boolean
  worktreePath: string
  committedAt: number
  author: string
  aheadBehind: string
  subject: string
}

export const FOR_EACH_REF_SEPARATOR = '\x1f'

export function parseForEachRef(text: string): RawBranchRecord[] {
  return text
    .split('\n')
    .filter((line) => line.length > 0)
    .flatMap((line) => {
      const fields = line.split(FOR_EACH_REF_SEPARATOR)
      if (fields.length < 8) return []
      const [name, oid, head, worktreePath, committedAt, author, aheadBehind, ...subject] = fields
      return [
        {
          name,
          oid,
          isHead: head === '*',
          worktreePath,
          committedAt: Number.parseInt(committedAt, 10) || 0,
          author,
          aheadBehind,
          subject: subject.join(FOR_EACH_REF_SEPARATOR)
        }
      ]
    })
}

export function parseAheadBehind(value: string): { ahead: number; behind: number } | null {
  const match = /^(\d+)\s+(\d+)$/.exec(value.trim())
  return match ? { ahead: Number(match[1]), behind: Number(match[2]) } : null
}

export function parseZeroContextHunks(text: string): GitLineChange[] {
  const changes: GitLineChange[] = []
  for (const line of text.split('\n')) {
    const match = /^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line)
    if (!match) continue
    const oldCount = match[1] === undefined ? 1 : Number(match[1])
    const newStart = Number(match[2])
    const newCount = match[3] === undefined ? 1 : Number(match[3])
    if (newCount === 0) changes.push({ kind: 'deleted', start: newStart, end: newStart })
    else if (oldCount === 0) changes.push({ kind: 'added', start: newStart, end: newStart + newCount - 1 })
    else changes.push({ kind: 'modified', start: newStart, end: newStart + newCount - 1 })
  }
  return changes
}

/** `.git/HEAD` holds either `ref: refs/heads/<name>` or a bare commit id. */
export function parseHeadFile(content: string): { branch: string | null; detachedOid: string | null } {
  const trimmed = content.trim()
  const symbolic = /^ref:\s*refs\/heads\/(.+)$/.exec(trimmed)
  if (symbolic) return { branch: symbolic[1], detachedOid: null }
  return { branch: null, detachedOid: isHexOid(trimmed) ? trimmed : null }
}

export function parseGitVersion(text: string): [number, number] | null {
  const match = /git version (\d+)\.(\d+)/.exec(text)
  return match ? [Number(match[1]), Number(match[2])] : null
}

function segmentsUnder(parent: string, candidate: string): string[] | null {
  const rel = relative(parent, candidate)
  if (rel === '') return []
  if (rel.startsWith('..') || isAbsolute(rel)) return null
  return rel.split(sep)
}

// The watcher only cares about HEAD, the index, merges and local branch refs; object writes and lock files are noise.
export function isWatchedGitPath(candidate: string, dirs: { gitDir: string; commonDir: string }): boolean {
  const inGitDir = segmentsUnder(dirs.gitDir, candidate)
  if (inGitDir && (inGitDir.length === 0 || (inGitDir.length === 1 && GIT_DIR_FILES.has(inGitDir[0])))) return true
  const inCommonDir = segmentsUnder(dirs.commonDir, candidate)
  if (!inCommonDir) return false
  if (inCommonDir.length === 0) return true
  if (inCommonDir.length === 1) return inCommonDir[0] === 'packed-refs' || inCommonDir[0] === 'refs'
  if (inCommonDir[0] !== 'refs' || inCommonDir[1] !== 'heads') return false
  return !inCommonDir[inCommonDir.length - 1].endsWith('.lock')
}
