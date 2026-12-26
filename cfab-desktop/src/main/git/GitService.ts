// Read-only git views of a project source root, for the Code section. Every call re-checks the root against the
// project allowlist, validates refs and paths before git sees them, runs from the repository's toplevel and maps
// repo paths onto the root through `--show-prefix`, so a root inside a larger repository works the same way.
// No electron import: the harness drives this class directly.
import { readFile } from 'node:fs/promises'
import { basename, isAbsolute, join, resolve } from 'node:path'
import type { SourceEntry } from '../../shared/types/code'
import type {
  GitBlob,
  GitBranchInfo,
  GitBranchList,
  GitChangeList,
  GitDrift,
  GitErrorCode,
  GitFileComparison,
  GitFileList,
  GitLineChangeResult,
  GitLineChangeTarget,
  GitPatch,
  GitRepoInfo
} from '../../shared/types/git'
import {
  isHexOid,
  isSafeBranchName,
  isSafeRelPath,
  parseAheadBehind,
  parseForEachRef,
  parseGitVersion,
  parseHeadFile,
  parseLsTree,
  parseNameStatus,
  parseStatusV2,
  parseZeroContextHunks,
  splitNul,
  toRepoPath,
  toRootRel
} from './gitParse'
import { runGit, type GitRunResult, type GitSubcommand } from './gitRunner'

const CONTEXT_TTL_MS = 10_000
const QUICK_TIMEOUT_MS = 5_000
const STATUS_TIMEOUT_MS = 20_000
const MAX_CHANGES = 20_000
const MAX_FILE_LIST = 100_000
const MAX_BRANCHES = 1000
const MAX_BLOB_BYTES = 5 * 1024 * 1024
const MAX_PATCH_BYTES = 8 * 1024 * 1024
const MAX_LIST_BYTES = 32 * 1024 * 1024
const BINARY_SNIFF_BYTES = 8000
const AHEAD_BEHIND_FALLBACK_CAP = 200
/** `%(ahead-behind:)` arrived in git 2.41. */
const AHEAD_BEHIND_MIN_VERSION: [number, number] = [2, 41]
const HIDDEN_ENTRY_NAMES = new Set(['node_modules', '.git'])

export interface GitServiceDeps {
  isAllowedRoot: (root: string) => Promise<boolean>
}

interface RepoContext {
  toplevel: string
  /** Empty, or the root's repo-relative directory with a trailing slash. */
  prefix: string
  gitDir: string
  commonDir: string
}

type RepoResolution =
  | { kind: 'repo'; ctx: RepoContext }
  | { kind: 'not-allowed' | 'not-repo' | 'git-unavailable' | 'unsafe'; reason?: string }

type CommitResolution = { oid: string } | { error: GitErrorCode }

function failureCode(result: GitRunResult): GitErrorCode {
  return result.timedOut ? 'timeout' : 'failed'
}

function pathspec(ctx: RepoContext): string[] {
  return ctx.prefix ? ['--', ctx.prefix.replace(/\/$/, '')] : []
}

function versionAtLeast(version: [number, number] | null, minimum: [number, number]): boolean {
  if (!version) return false
  return version[0] > minimum[0] || (version[0] === minimum[0] && version[1] >= minimum[1])
}

export class GitService {
  private readonly deps: GitServiceDeps
  private readonly contexts = new Map<string, { at: number; value: Promise<RepoResolution> }>()
  private readonly inFlight = new Map<string, Promise<unknown>>()
  private version: Promise<[number, number] | null> | null = null

  constructor(deps: GitServiceDeps) {
    this.deps = deps
  }

  async repoInfo(root: string): Promise<GitRepoInfo> {
    const repo = await this.resolveRepo(root)
    if (repo.kind !== 'repo') return repo
    const { ctx } = repo
    let headFile = ''
    try {
      headFile = await readFile(join(ctx.gitDir, 'HEAD'), 'utf-8')
    } catch {
      // An unreadable HEAD reads as detached with no commit.
    }
    const parsed = parseHeadFile(headFile)
    const commit = await this.resolveCommit(ctx, 'HEAD')
    const oid = 'oid' in commit ? commit.oid : null
    return {
      kind: 'repo',
      toplevel: ctx.toplevel,
      prefix: ctx.prefix,
      isLinkedWorktree: ctx.gitDir !== ctx.commonDir,
      head: { branch: parsed.branch, oid, detached: parsed.branch === null, unborn: parsed.branch !== null && oid === null }
    }
  }

  /** The directories the watcher follows; `null` when the root is not an allowed repository. */
  async watchDirs(root: string): Promise<{ gitDir: string; commonDir: string } | null> {
    const repo = await this.resolveRepo(root)
    return repo.kind === 'repo' ? { gitDir: repo.ctx.gitDir, commonDir: repo.ctx.commonDir } : null
  }

  status(root: string): Promise<GitChangeList> {
    return this.singleFlight(`status\0${root}`, async () => {
      const repo = await this.resolveRepo(root)
      if (repo.kind !== 'repo') return emptyChanges(repoError(repo))
      const { ctx } = repo
      const result = await this.git(
        ctx,
        'status',
        ['--porcelain=v2', '-z', '--untracked-files=normal', '--ignore-submodules=dirty', ...pathspec(ctx)],
        STATUS_TIMEOUT_MS,
        MAX_LIST_BYTES
      )
      if (!result.ok) return emptyChanges(failureCode(result))
      return capChanges(parseStatusV2(result.stdout.toString('utf-8'), ctx.prefix), result.truncated)
    })
  }

  compare(root: string, base: string, head: string): Promise<GitChangeList> {
    return this.singleFlight(`compare\0${root}\0${base}\0${head}`, async () => {
      const repo = await this.resolveRepo(root)
      if (repo.kind !== 'repo') return emptyChanges(repoError(repo))
      const { ctx } = repo
      const range = await this.resolveRange(ctx, base, head)
      if ('error' in range) return emptyChanges(range.error)
      const result = await this.git(
        ctx,
        'diff',
        ['--name-status', '-z', '-M', '--no-ext-diff', '--no-textconv', range.from, range.headOid, ...pathspec(ctx)],
        STATUS_TIMEOUT_MS,
        MAX_LIST_BYTES
      )
      if (!result.ok) return emptyChanges(failureCode(result))
      const list = capChanges(parseNameStatus(result.stdout.toString('utf-8'), ctx.prefix), result.truncated)
      return { ...list, mergeBase: range.mergeBase, baseOid: range.baseOid, headOid: range.headOid }
    })
  }

  async compareFile(root: string, base: string, head: string, relPath: string, oldRelPath?: string): Promise<GitFileComparison> {
    const missing: GitBlob = { exists: false, content: '' }
    const fail = (error: GitErrorCode): GitFileComparison => ({ ok: false, error, mergeBase: null, original: missing, modified: missing })
    if (!isSafeRelPath(relPath) || relPath === '' || (oldRelPath !== undefined && (!isSafeRelPath(oldRelPath) || oldRelPath === ''))) {
      return fail('bad-ref')
    }
    const repo = await this.resolveRepo(root)
    if (repo.kind !== 'repo') return fail(repoError(repo))
    const { ctx } = repo
    const range = await this.resolveRange(ctx, base, head)
    if ('error' in range) return fail(range.error)
    const [original, modified] = await Promise.all([
      this.blobAt(ctx, range.from, oldRelPath ?? relPath),
      this.blobAt(ctx, range.headOid, relPath)
    ])
    return { ok: true, mergeBase: range.mergeBase, original, modified }
  }

  async readBlob(root: string, ref: string, relPath: string): Promise<GitBlob> {
    if (!isSafeRelPath(relPath) || relPath === '') return { exists: false, content: '' }
    const repo = await this.resolveRepo(root)
    if (repo.kind !== 'repo') return { exists: false, content: '' }
    const commit = await this.resolveCommit(repo.ctx, ref)
    if ('error' in commit) return { exists: false, content: '' }
    return this.blobAt(repo.ctx, commit.oid, relPath)
  }

  async listTreeDir(root: string, ref: string, relPath: string): Promise<SourceEntry[] | null> {
    if (!isSafeRelPath(relPath)) return null
    const repo = await this.resolveRepo(root)
    if (repo.kind !== 'repo') return null
    const { ctx } = repo
    const commit = await this.resolveCommit(ctx, ref)
    if ('error' in commit) return null
    const dir = toRepoPath(ctx.prefix, relPath)
    const result = await this.git(ctx, 'ls-tree', ['-z', '--full-name', commit.oid, ...(dir ? ['--', `${dir}/`] : [])], QUICK_TIMEOUT_MS * 2, MAX_LIST_BYTES)
    if (!result.ok) return null
    const entries: SourceEntry[] = parseLsTree(result.stdout.toString('utf-8'), ctx.prefix)
      .map((entry) => ({ name: basename(entry.path), path: entry.path, isDirectory: entry.type === 'tree' }))
      .filter((entry) => !HIDDEN_ENTRY_NAMES.has(entry.name))
    entries.sort((a, b) => {
      if (a.isDirectory !== b.isDirectory) return a.isDirectory ? -1 : 1
      return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
    })
    return entries
  }

  listFiles(root: string, ref?: string): Promise<GitFileList> {
    return this.singleFlight(`files\0${root}\0${ref ?? ''}`, async () => {
      const repo = await this.resolveRepo(root)
      if (repo.kind !== 'repo') return { ok: false, error: repoError(repo), files: [], truncated: false }
      const { ctx } = repo
      let result: GitRunResult
      if (ref === undefined) {
        result = await this.git(ctx, 'ls-files', ['-z', '-c', '-o', '--exclude-standard', ...pathspec(ctx)], STATUS_TIMEOUT_MS, MAX_LIST_BYTES)
      } else {
        const commit = await this.resolveCommit(ctx, ref)
        if ('error' in commit) return { ok: false, error: commit.error, files: [], truncated: false }
        result = await this.git(ctx, 'ls-tree', ['-r', '-z', '--name-only', '--full-name', commit.oid, ...pathspec(ctx)], STATUS_TIMEOUT_MS, MAX_LIST_BYTES)
      }
      if (!result.ok) return { ok: false, error: failureCode(result), files: [], truncated: false }
      const unique = new Set<string>()
      for (const repoPath of splitNul(result.stdout.toString('utf-8'))) {
        const rel = toRootRel(repoPath, ctx.prefix)
        if (rel !== null) unique.add(rel)
        if (unique.size >= MAX_FILE_LIST) break
      }
      return { ok: true, files: [...unique], truncated: result.truncated || unique.size >= MAX_FILE_LIST }
    })
  }

  async patch(root: string, base: string, head: string): Promise<GitPatch> {
    const repo = await this.resolveRepo(root)
    if (repo.kind !== 'repo') return { ok: false, error: repoError(repo), text: '', truncated: false, mergeBase: null }
    const { ctx } = repo
    const range = await this.resolveRange(ctx, base, head)
    if ('error' in range) return { ok: false, error: range.error, text: '', truncated: false, mergeBase: null }
    const args = ['-M', '--no-ext-diff', '--no-textconv', '--no-color', '--src-prefix=a/', '--dst-prefix=b/']
    if (ctx.prefix) args.push(`--relative=${ctx.prefix}`)
    args.push(range.from, range.headOid)
    const result = await this.git(ctx, 'diff', args, STATUS_TIMEOUT_MS, MAX_PATCH_BYTES)
    if (!result.ok) return { ok: false, error: failureCode(result), text: '', truncated: false, mergeBase: range.mergeBase }
    return {
      ok: true,
      text: result.stdout.toString('utf-8'),
      truncated: result.truncated,
      mergeBase: range.mergeBase,
      headOid: range.headOid
    }
  }

  async lineChanges(root: string, relPath: string, target?: GitLineChangeTarget): Promise<GitLineChangeResult> {
    if (!isSafeRelPath(relPath) || relPath === '') return { ok: false, error: 'bad-ref', changes: [] }
    const repo = await this.resolveRepo(root)
    if (repo.kind !== 'repo') return { ok: false, error: repoError(repo), changes: [] }
    const { ctx } = repo
    const repoPath = toRepoPath(ctx.prefix, relPath)
    const diffArgs = ['--no-ext-diff', '--no-textconv', '--no-color', '-U0']

    if (!target) {
      const tracked = await this.git(ctx, 'ls-files', ['-z', '--', repoPath], QUICK_TIMEOUT_MS)
      if (!tracked.ok) return { ok: false, error: failureCode(tracked), changes: [] }
      const head = await this.resolveCommit(ctx, 'HEAD')
      if (tracked.stdout.length === 0 || 'error' in head) return { ok: true, changes: [], untracked: true }
      const result = await this.git(ctx, 'diff', [...diffArgs, head.oid, '--', repoPath], QUICK_TIMEOUT_MS * 2, MAX_PATCH_BYTES)
      if (!result.ok) return { ok: false, error: failureCode(result), changes: [] }
      return { ok: true, changes: parseZeroContextHunks(result.stdout.toString('utf-8')) }
    }

    const range = await this.resolveRange(ctx, target.base ?? 'HEAD', target.ref)
    if ('error' in range) return { ok: false, error: range.error, changes: [] }
    const result = await this.git(ctx, 'diff', [...diffArgs, range.from, range.headOid, '--', repoPath], QUICK_TIMEOUT_MS * 2, MAX_PATCH_BYTES)
    if (!result.ok) return { ok: false, error: failureCode(result), changes: [] }
    return { ok: true, changes: parseZeroContextHunks(result.stdout.toString('utf-8')) }
  }

  async drift(root: string, commit: string, branch: string): Promise<GitDrift> {
    if (!isHexOid(commit)) return { status: 'unknown-commit' }
    const repo = await this.resolveRepo(root)
    if (repo.kind !== 'repo') return { status: 'error', error: repoError(repo) }
    const { ctx } = repo
    const [from, to] = await Promise.all([this.resolveCommit(ctx, commit), this.resolveCommit(ctx, branch)])
    if ('error' in from) return { status: 'unknown-commit' }
    if ('error' in to) return { status: 'error', error: to.error }
    const [count, ancestor] = await Promise.all([
      this.git(ctx, 'rev-list', ['--count', `${from.oid}..${to.oid}`], QUICK_TIMEOUT_MS),
      this.git(ctx, 'merge-base', ['--is-ancestor', from.oid, to.oid], QUICK_TIMEOUT_MS)
    ])
    if (!count.ok) return { status: 'error', error: failureCode(count) }
    return { status: 'ok', count: Number.parseInt(count.stdout.toString('utf-8'), 10) || 0, ancestor: ancestor.exitCode === 0 }
  }

  listBranches(root: string, base?: string): Promise<GitBranchList> {
    return this.singleFlight(`branches\0${root}\0${base ?? ''}`, async () => {
      const repo = await this.resolveRepo(root)
      if (repo.kind !== 'repo') return { ok: false, error: repoError(repo), branches: [], truncated: false }
      const { ctx } = repo
      if (base !== undefined && !isSafeBranchName(base)) return { ok: false, error: 'bad-ref', branches: [], truncated: false }

      const baseCommit = await this.resolveCommit(ctx, base ?? 'HEAD')
      const baseArg = 'error' in baseCommit ? null : baseCommit.oid
      const inlineAheadBehind = baseArg !== null && versionAtLeast(await this.gitVersion(ctx), AHEAD_BEHIND_MIN_VERSION)
      const format = [
        '%(refname:strip=2)',
        '%(objectname)',
        '%(HEAD)',
        '%(worktreepath)',
        '%(committerdate:unix)',
        '%(authorname)',
        inlineAheadBehind ? `%(ahead-behind:${baseArg})` : '',
        '%(contents:subject)'
      ].join('%1f')
      const result = await this.git(
        ctx,
        'for-each-ref',
        [`--format=${format}`, '--sort=-committerdate', `--count=${MAX_BRANCHES + 1}`, 'refs/heads/'],
        STATUS_TIMEOUT_MS
      )
      if (!result.ok) return { ok: false, error: failureCode(result), branches: [], truncated: false }

      const records = parseForEachRef(result.stdout.toString('utf-8'))
      const truncated = records.length > MAX_BRANCHES
      const branches: GitBranchInfo[] = records.slice(0, MAX_BRANCHES).map((record) => {
        const counts = inlineAheadBehind ? parseAheadBehind(record.aheadBehind) : null
        return {
          name: record.name,
          oid: record.oid,
          isHead: record.isHead,
          ...(record.worktreePath ? { worktreePath: record.worktreePath } : {}),
          subject: record.subject,
          author: record.author,
          committedAt: record.committedAt,
          ...(counts ? counts : {})
        }
      })
      if (baseArg !== null && !inlineAheadBehind) await this.fillAheadBehind(ctx, baseArg, branches)
      branches.sort((a, b) => Number(b.isHead) - Number(a.isHead))
      const headBranch = parseHeadFile(await readFile(join(ctx.gitDir, 'HEAD'), 'utf-8').catch(() => '')).branch
      return { ok: true, branches, truncated, ...(baseArg !== null ? { base: base ?? headBranch ?? 'HEAD' } : {}) }
    })
  }

  // Older git has no `%(ahead-behind:)`; counting per branch is bounded so a repo with thousands of branches stays responsive.
  private async fillAheadBehind(ctx: RepoContext, baseOid: string, branches: GitBranchInfo[]): Promise<void> {
    await Promise.all(
      branches.slice(0, AHEAD_BEHIND_FALLBACK_CAP).map(async (branch) => {
        const result = await this.git(ctx, 'rev-list', ['--left-right', '--count', `${baseOid}...${branch.oid}`], QUICK_TIMEOUT_MS)
        // `--left-right` counts base-only commits first, branch-only second.
        const sides = result.ok ? /^(\d+)\s+(\d+)/.exec(result.stdout.toString('utf-8').trim()) : null
        if (!sides) return
        branch.behind = Number(sides[1])
        branch.ahead = Number(sides[2])
      })
    )
  }

  private async blobAt(ctx: RepoContext, oid: string, relPath: string): Promise<GitBlob> {
    const result = await this.git(ctx, 'cat-file', ['blob', `${oid}:${toRepoPath(ctx.prefix, relPath)}`], QUICK_TIMEOUT_MS * 2, MAX_BLOB_BYTES)
    if (result.truncated) return { exists: true, content: '', tooLarge: true }
    if (!result.ok) return { exists: false, content: '' }
    if (result.stdout.subarray(0, BINARY_SNIFF_BYTES).includes(0)) return { exists: true, content: '', binary: true }
    return { exists: true, content: result.stdout.toString('utf-8') }
  }

  // Three-dot semantics: diff from the merge-base, falling back to the base itself for unrelated histories.
  private async resolveRange(
    ctx: RepoContext,
    base: string,
    head: string
  ): Promise<{ from: string; mergeBase: string | null; baseOid: string; headOid: string } | { error: GitErrorCode }> {
    const [baseCommit, headCommit] = await Promise.all([this.resolveCommit(ctx, base), this.resolveCommit(ctx, head)])
    if ('error' in baseCommit) return baseCommit
    if ('error' in headCommit) return headCommit
    const result = await this.git(ctx, 'merge-base', [baseCommit.oid, headCommit.oid], QUICK_TIMEOUT_MS)
    const mergeBase = result.ok ? result.stdout.toString('utf-8').trim() || null : null
    return { from: mergeBase ?? baseCommit.oid, mergeBase, baseOid: baseCommit.oid, headOid: headCommit.oid }
  }

  // Branch names are passed fully qualified, so a branch can never be mistaken for a tag, a remote or an option.
  private async resolveCommit(ctx: RepoContext, spec: string): Promise<CommitResolution> {
    let arg: string
    if (spec === 'HEAD') arg = 'HEAD'
    else if (typeof spec === 'string' && isHexOid(spec)) arg = spec
    else if (typeof spec === 'string' && isSafeBranchName(spec)) arg = `refs/heads/${spec}`
    else return { error: 'bad-ref' }
    const result = await this.git(ctx, 'rev-parse', ['--verify', '-q', `${arg}^{commit}`], QUICK_TIMEOUT_MS)
    if (!result.ok) return { error: result.timedOut ? 'timeout' : 'unknown-ref' }
    return { oid: result.stdout.toString('utf-8').trim() }
  }

  private resolveRepo(root: string): Promise<RepoResolution> {
    const cached = this.contexts.get(root)
    if (cached && Date.now() - cached.at < CONTEXT_TTL_MS) return cached.value
    const value = this.discoverRepo(root)
    this.contexts.set(root, { at: Date.now(), value })
    return value
  }

  private async discoverRepo(root: string): Promise<RepoResolution> {
    if (typeof root !== 'string' || !isAbsolute(root) || !(await this.deps.isAllowedRoot(root))) {
      this.contexts.delete(root)
      return { kind: 'not-allowed' }
    }
    const result = await runGit(
      'rev-parse',
      ['--show-prefix', '--path-format=absolute', '--show-toplevel', '--git-dir', '--git-common-dir'],
      { cwd: root, timeoutMs: QUICK_TIMEOUT_MS }
    )
    if (result.spawnFailed) return { kind: 'git-unavailable', reason: result.stderr }
    if (!result.ok) {
      if (/dubious ownership/i.test(result.stderr)) return { kind: 'unsafe', reason: result.stderr.trim() }
      return { kind: 'not-repo' }
    }
    const [prefix = '', toplevel = '', gitDir = '', commonDir = ''] = result.stdout.toString('utf-8').split('\n')
    if (!toplevel) return { kind: 'not-repo' }
    return {
      kind: 'repo',
      ctx: { prefix, toplevel: resolve(root, toplevel), gitDir: resolve(root, gitDir), commonDir: resolve(root, commonDir) }
    }
  }

  private gitVersion(ctx: RepoContext): Promise<[number, number] | null> {
    if (!this.version) {
      this.version = runGit('version', [], { cwd: ctx.toplevel, timeoutMs: QUICK_TIMEOUT_MS }).then((result) =>
        parseGitVersion(result.stdout.toString('utf-8'))
      )
    }
    return this.version
  }

  private git(ctx: RepoContext, subcommand: GitSubcommand, args: string[], timeoutMs: number, maxBytes?: number): Promise<GitRunResult> {
    return runGit(subcommand, args, { cwd: ctx.toplevel, timeoutMs, maxBytes })
  }

  // A polling navigator and a Branches tab asking for the same thing share one git process.
  private singleFlight<T>(key: string, run: () => Promise<T>): Promise<T> {
    const existing = this.inFlight.get(key) as Promise<T> | undefined
    if (existing) return existing
    const promise = run().finally(() => this.inFlight.delete(key))
    this.inFlight.set(key, promise)
    return promise
  }
}

function repoError(repo: { kind: string }): GitErrorCode {
  return repo.kind === 'not-allowed' ? 'not-allowed' : 'not-repo'
}

function emptyChanges(error: GitErrorCode): GitChangeList {
  return { ok: false, error, changes: [], truncated: false }
}

function capChanges(changes: GitChangeList['changes'], truncated: boolean): GitChangeList {
  if (changes.length <= MAX_CHANGES) return { ok: true, changes, truncated }
  return { ok: true, changes: changes.slice(0, MAX_CHANGES), truncated: true }
}

