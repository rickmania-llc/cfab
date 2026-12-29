// Runs GitService against throwaway repositories with the awkward cases (a root inside a larger repo, odd file names,
// a conflict, worktrees, an unborn branch). Each `.git` must be byte-identical afterwards: the service only reads.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync } from 'node:fs'
import { mkdir, mkdtemp, readdir, readFile, rm, unlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { reconstructDiffFile } from '../src/main/code/diffArtifactLoader'
import { GitService } from '../src/main/git/GitService'
import { isSafeBranchName, isSafeRelPath, isWatchedGitPath, splitNul } from '../src/main/git/gitParse'
import { runGit } from '../src/main/git/gitRunner'
import { isPathWithin } from '../src/main/watch/projectRootAllowlist'

// Setup commands ignore the user's git config and hooks; the service under test runs with the real config.
const SETUP_ENV = {
  ...process.env,
  GIT_CONFIG_GLOBAL: '/dev/null',
  GIT_CONFIG_NOSYSTEM: '1',
  GIT_AUTHOR_NAME: 'Harness',
  GIT_AUTHOR_EMAIL: 'harness@example.invalid',
  GIT_COMMITTER_NAME: 'Harness',
  GIT_COMMITTER_EMAIL: 'harness@example.invalid'
}

function git(cwd: string, ...args: string[]): string {
  return execFileSync('git', args, { cwd, env: SETUP_ENV, encoding: 'utf-8', stdio: ['ignore', 'pipe', 'pipe'] }).trim()
}

async function write(path: string, content: string | Buffer): Promise<void> {
  await mkdir(join(path, '..'), { recursive: true })
  await writeFile(path, content)
}

async function hashTree(dir: string): Promise<string> {
  const hash = createHash('sha256')
  const walk = async (current: string): Promise<void> => {
    const entries = (await readdir(current, { withFileTypes: true })).sort((a, b) => a.name.localeCompare(b.name))
    for (const entry of entries) {
      const full = join(current, entry.name)
      if (entry.isDirectory()) await walk(full)
      else {
        hash.update(full)
        hash.update(await readFile(full))
      }
    }
  }
  await walk(dir)
  return hash.digest('hex')
}

let passed = 0
async function check(name: string, run: () => Promise<void> | void): Promise<void> {
  await run()
  passed += 1
  console.log(`  ok  ${name}`)
}

async function main(): Promise<void> {
  const tmp = await mkdtemp(join(tmpdir(), 'cfab-git-harness-'))
  const repo = join(tmp, 'repo')
  const app = join(repo, 'app')
  const plain = join(tmp, 'plain')
  const conflict = join(tmp, 'conflict')
  const unborn = join(tmp, 'unborn')
  const linked = join(tmp, 'linked')
  const detached = join(tmp, 'detached')
  const outside = join(tmp, 'outside')

  try {
    await mkdir(repo, { recursive: true })
    git(repo, 'init', '-q', '-b', 'main')
    await write(join(app, 'src/a.ts'), 'one\ntwo\nthree\nfour\nfive\n')
    await write(join(app, 'src/b.ts'), 'b\n')
    await write(join(app, 'keep.txt'), 'keep\n')
    await write(join(app, 'old-name.ts'), 'export const renamed = true\nconst padding = 1\nconst more = 2\n')
    await write(join(app, 'bin.dat'), Buffer.from([0, 1, 2, 3, 0, 255]))
    await write(join(app, '-dash.txt'), 'dash\n')
    await write(join(app, ':colon.txt'), 'colon\n')
    await write(join(app, 'space name.txt'), 'space\n')
    await write(join(app, 'ünï.txt'), 'unicode\n')
    await write(join(app, '.gitignore'), 'ignored.log\n')
    await write(join(repo, 'other/x.txt'), 'outside the root\n')
    await write(join(repo, 'other/moving.txt'), 'moves into the root\nline two\nline three\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'base')

    git(repo, 'checkout', '-q', '-b', 'dev-feature')
    await write(join(app, 'src/a.ts'), 'one\nTWO\nthree\nfour\nfive\nsix\n')
    await unlink(join(app, 'src/b.ts'))
    git(repo, 'mv', 'app/old-name.ts', 'app/new-name.ts')
    git(repo, 'mv', 'other/moving.txt', 'app/moved-in.txt')
    await write(join(app, 'src/c.ts'), 'c\n')
    await write(join(app, 'bin.dat'), Buffer.from([0, 9, 9, 9]))
    await write(join(repo, 'other/x.txt'), 'changed outside\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'feature work')
    const firstFeatureCommit = git(repo, 'rev-parse', 'HEAD')
    await write(join(app, 'src/c.ts'), 'c\nc2\n')
    git(repo, 'commit', '-q', '-am', 'more feature work')
    git(repo, 'branch', 'feature/slash')

    git(repo, 'checkout', '-q', 'main')
    await write(join(app, 'keep.txt'), 'keep changed on main after the fork\n')
    git(repo, 'commit', '-q', '-am', 'main moves on')
    const expectedMergeBase = git(repo, 'merge-base', 'main', 'dev-feature')

    git(repo, 'worktree', 'add', '-q', '-b', 'wt-branch', linked, 'main')
    git(repo, 'worktree', 'add', '-q', '--detach', detached, 'main')

    await write(join(app, 'src/a.ts'), 'one\ntwo\nthree changed\nfour\nfive\nappended\n')
    await write(join(app, 'staged.ts'), 'staged\n')
    git(repo, 'add', 'app/staged.ts')
    await unlink(join(app, 'space name.txt'))
    await write(join(app, 'u.txt'), 'untracked\n')
    await write(join(app, 'newdir/f.txt'), 'untracked dir\n')
    await write(join(app, 'ignored.log'), 'ignored\n')

    await mkdir(plain, { recursive: true })
    await mkdir(outside, { recursive: true })

    await mkdir(conflict, { recursive: true })
    git(conflict, 'init', '-q', '-b', 'main')
    await write(join(conflict, 'f.txt'), 'base\n')
    git(conflict, 'add', '-A')
    git(conflict, 'commit', '-q', '-m', 'base')
    git(conflict, 'checkout', '-q', '-b', 'other')
    await write(join(conflict, 'f.txt'), 'theirs\n')
    git(conflict, 'commit', '-q', '-am', 'theirs')
    git(conflict, 'checkout', '-q', 'main')
    await write(join(conflict, 'f.txt'), 'ours\n')
    git(conflict, 'commit', '-q', '-am', 'ours')
    try {
      git(conflict, 'merge', '-q', 'other')
    } catch {
      // The conflict is the point.
    }

    await mkdir(unborn, { recursive: true })
    git(unborn, 'init', '-q', '-b', 'trunk')
    await write(join(unborn, 'new.txt'), 'new\n')

    // Settle every index's stat cache with a normal status before taking the read-only baseline.
    for (const dir of [repo, conflict, unborn, linked, detached]) git(dir, 'status', '--porcelain')
    const gitDirs = [join(repo, '.git'), join(conflict, '.git'), join(unborn, '.git')]
    const before = await Promise.all(gitDirs.map(hashTree))

    const allowed = [repo, plain, conflict, unborn, linked, detached]
    const service = new GitService({ isAllowedRoot: async (root) => allowed.some((dir) => isPathWithin(dir, root)) })

    console.log('git service harness')

    await check('validators refuse option-like, range and reflog refs and escaping paths', () => {
      for (const bad of ['-x', 'a..b', 'HEAD@{1}', '@', 'x.lock', '.hidden', 'a//b', 'a b', 'a:b', 'a~1', 'a^', 'trail/', '']) {
        assert.equal(isSafeBranchName(bad), false, bad)
      }
      for (const good of ['main', 'dev-feature', 'feature/slash', 'v1.2', 'dev-1-atlas-portal-plan']) {
        assert.equal(isSafeBranchName(good), true, good)
      }
      for (const bad of ['../x', 'a/../b', '/abs', 'a//b', './a', 'a\\b']) assert.equal(isSafeRelPath(bad), false, bad)
      for (const good of ['', 'a', '-dash.txt', ':colon.txt', 'dir/space name.txt']) assert.equal(isSafeRelPath(good), true, good)
    })

    await check('the watcher filter keeps HEAD, index and local branch refs only', () => {
      const dirs = { gitDir: '/r/.git', commonDir: '/r/.git' }
      for (const yes of ['/r/.git', '/r/.git/HEAD', '/r/.git/index', '/r/.git/MERGE_HEAD', '/r/.git/packed-refs', '/r/.git/refs', '/r/.git/refs/heads', '/r/.git/refs/heads/a/b']) {
        assert.equal(isWatchedGitPath(yes, dirs), true, yes)
      }
      for (const no of ['/r/.git/objects/ab/cd', '/r/.git/index.lock', '/r/.git/refs/heads/x.lock', '/r/.git/refs/tags/v1', '/r/.git/logs/HEAD', '/r/.git/worktrees/w/HEAD', '/r/src']) {
        assert.equal(isWatchedGitPath(no, dirs), false, no)
      }
    })

    await check('repoInfo maps a subdirectory root through its prefix', async () => {
      const info = await service.repoInfo(app)
      assert.equal(info.kind, 'repo')
      if (info.kind !== 'repo') return
      assert.equal(info.prefix, 'app/')
      assert.equal(info.head.branch, 'main')
      assert.equal(info.head.detached, false)
      assert.equal(info.isLinkedWorktree, false)
    })

    await check('repoInfo refuses roots outside the allowlist and reports non-repos', async () => {
      assert.equal((await service.repoInfo(outside)).kind, 'not-allowed')
      assert.equal((await service.repoInfo('relative/path')).kind, 'not-allowed')
      assert.equal((await service.repoInfo(plain)).kind, 'not-repo')
    })

    await check('status reports working-tree changes inside the root only', async () => {
      const status = await service.status(app)
      assert.equal(status.ok, true)
      const byPath = new Map(status.changes.map((change) => [change.path, change]))
      assert.equal(byPath.get('src/a.ts')?.code, 'M')
      assert.equal(byPath.get('staged.ts')?.code, 'A')
      assert.equal(byPath.get('space name.txt')?.code, 'D')
      assert.equal(byPath.get('u.txt')?.code, 'U')
      assert.equal(byPath.get('newdir')?.code, 'U')
      assert.equal(byPath.get('newdir')?.isDir, true)
      assert.equal(byPath.has('ignored.log'), false)
      assert.equal(status.changes.some((change) => change.path.startsWith('other/') || change.path.startsWith('app/')), false)
    })

    await check('compare uses the merge-base and maps renames across the root boundary', async () => {
      const result = await service.compare(app, 'main', 'dev-feature')
      assert.equal(result.ok, true)
      assert.equal(result.mergeBase, expectedMergeBase)
      const byPath = new Map(result.changes.map((change) => [change.path, change]))
      assert.equal(byPath.get('src/a.ts')?.code, 'M')
      assert.equal(byPath.get('src/b.ts')?.code, 'D')
      assert.equal(byPath.get('src/c.ts')?.code, 'A')
      assert.equal(byPath.get('new-name.ts')?.code, 'R')
      assert.equal(byPath.get('new-name.ts')?.oldPath, 'old-name.ts')
      assert.equal(byPath.get('moved-in.txt')?.code, 'A')
      assert.equal(byPath.get('bin.dat')?.code, 'M')
      assert.equal(byPath.has('keep.txt'), false, 'a change made on main after the fork is not part of the branch')
      assert.equal(result.changes.length, 6)
    })

    await check('compare refuses unsafe refs and reports unknown ones', async () => {
      for (const bad of ['-x', 'a..b', 'HEAD@{1}']) assert.equal((await service.compare(app, 'main', bad)).error, 'bad-ref', bad)
      assert.equal((await service.compare(app, 'main', 'no-such-branch')).error, 'unknown-ref')
    })

    await check('compareFile reads both sides of a rename, an added file and a binary', async () => {
      const renamed = await service.compareFile(app, 'main', 'dev-feature', 'new-name.ts', 'old-name.ts')
      assert.equal(renamed.original.exists, true)
      assert.equal(renamed.modified.content, 'export const renamed = true\nconst padding = 1\nconst more = 2\n')
      const added = await service.compareFile(app, 'main', 'dev-feature', 'src/c.ts')
      assert.equal(added.original.exists, false)
      assert.equal(added.modified.content, 'c\nc2\n')
      const binary = await service.compareFile(app, 'main', 'dev-feature', 'bin.dat')
      assert.equal(binary.modified.binary, true)
      assert.equal((await service.compareFile(app, 'main', 'dev-feature', '../other/x.txt')).ok, false)
    })

    await check('readBlob handles awkward names and refuses bad refs and paths', async () => {
      assert.equal((await service.readBlob(app, 'dev-feature', '-dash.txt')).content, 'dash\n')
      assert.equal((await service.readBlob(app, 'dev-feature', ':colon.txt')).content, 'colon\n')
      assert.equal((await service.readBlob(app, 'dev-feature', 'ünï.txt')).content, 'unicode\n')
      assert.equal((await service.readBlob(app, 'HEAD', 'space name.txt')).exists, true, 'deleted in the worktree, still in HEAD')
      assert.equal((await service.readBlob(app, firstFeatureCommit, 'src/c.ts')).content, 'c\n')
      for (const ref of ['-x', 'a..b', 'HEAD@{1}']) assert.equal((await service.readBlob(app, ref, 'keep.txt')).exists, false, ref)
      assert.equal((await service.readBlob(app, 'main', '../other/x.txt')).exists, false)
    })

    await check('listTreeDir lists one level of a ref, folders first', async () => {
      const top = await service.listTreeDir(app, 'dev-feature', '')
      assert.ok(top)
      assert.equal(top?.[0].name, 'src')
      assert.equal(top?.[0].isDirectory, true)
      const names = top?.map((entry) => entry.name) ?? []
      assert.ok(names.includes('new-name.ts') && !names.includes('old-name.ts'))
      const src = await service.listTreeDir(app, 'dev-feature', 'src')
      assert.deepEqual(src?.map((entry) => entry.path), ['src/a.ts', 'src/c.ts'])
      assert.equal(await service.listTreeDir(app, 'dev-feature', '../other'), null)
    })

    await check('listFiles covers tracked plus untracked files, or a ref tree', async () => {
      const worktree = await service.listFiles(app)
      assert.ok(worktree.files.includes('u.txt') && worktree.files.includes('newdir/f.txt') && worktree.files.includes('src/a.ts'))
      assert.equal(worktree.files.includes('ignored.log'), false)
      assert.equal(worktree.files.some((file) => file.startsWith('other/')), false)
      const atRef = await service.listFiles(app, 'dev-feature')
      assert.ok(atRef.files.includes('src/c.ts') && !atRef.files.includes('src/b.ts'))
    })

    await check('patch is relative to the root and carries rename headers', async () => {
      const patch = await service.patch(app, 'main', 'dev-feature')
      assert.equal(patch.ok, true)
      assert.ok(patch.text.includes('diff --git a/src/a.ts b/src/a.ts'))
      assert.ok(patch.text.includes('rename from old-name.ts'))
      assert.equal(patch.text.includes('other/x.txt'), false)
      assert.equal(patch.text.includes('keep.txt'), false)
    })

    await check('lineChanges reports worktree hunks, untracked files and ref hunks', async () => {
      const worktree = await service.lineChanges(app, 'src/a.ts')
      assert.deepEqual(worktree.changes, [
        { kind: 'modified', start: 3, end: 3 },
        { kind: 'added', start: 6, end: 6 }
      ])
      assert.equal((await service.lineChanges(app, 'u.txt')).untracked, true)
      const atRef = await service.lineChanges(app, 'src/a.ts', { ref: 'dev-feature', base: 'main' })
      assert.deepEqual(atRef.changes, [
        { kind: 'modified', start: 2, end: 2 },
        { kind: 'added', start: 6, end: 6 }
      ])
    })

    await check('drift counts commits since a tested commit', async () => {
      assert.deepEqual(await service.drift(app, firstFeatureCommit, 'dev-feature'), { status: 'ok', count: 1, ancestor: true })
      assert.deepEqual(await service.drift(app, '0a1b2c3d4e5f', 'dev-feature'), { status: 'unknown-commit' })
      assert.deepEqual(await service.drift(app, 'not-hex', 'dev-feature'), { status: 'unknown-commit' })
    })

    await check('listBranches puts HEAD first with ahead/behind and worktree paths', async () => {
      const list = await service.listBranches(app)
      assert.equal(list.ok, true)
      assert.equal(list.branches[0].name, 'main')
      assert.equal(list.branches[0].isHead, true)
      assert.equal(list.base, 'main')
      const feature = list.branches.find((branch) => branch.name === 'dev-feature')
      assert.equal(feature?.ahead, 2)
      assert.equal(feature?.behind, 1)
      assert.equal(feature?.subject, 'more feature work')
      assert.ok(list.branches.some((branch) => branch.name === 'feature/slash'))
      assert.equal(list.branches.find((branch) => branch.name === 'wt-branch')?.worktreePath, linked)
      assert.equal((await service.listBranches(app, 'bad..name')).error, 'bad-ref')
      const againstFeature = await service.listBranches(app, 'dev-feature')
      assert.equal(againstFeature.branches.find((branch) => branch.name === 'main')?.ahead, 1)
    })

    await check('older git without %(ahead-behind:) gets the same counts from rev-list', async () => {
      const legacy = new GitService({ isAllowedRoot: async (root) => allowed.some((dir) => isPathWithin(dir, root)) })
      ;(legacy as unknown as { version: Promise<[number, number]> }).version = Promise.resolve([2, 30])
      const feature = (await legacy.listBranches(app)).branches.find((branch) => branch.name === 'dev-feature')
      assert.equal(feature?.ahead, 2)
      assert.equal(feature?.behind, 1)
    })

    await check('linked and detached worktrees resolve their own HEAD', async () => {
      const linkedInfo = await service.repoInfo(linked)
      assert.ok(linkedInfo.kind === 'repo' && linkedInfo.isLinkedWorktree && linkedInfo.head.branch === 'wt-branch')
      const dirs = await service.watchDirs(linked)
      assert.ok(dirs && dirs.gitDir !== dirs.commonDir)
      const detachedInfo = await service.repoInfo(detached)
      assert.ok(detachedInfo.kind === 'repo' && detachedInfo.head.detached && detachedInfo.head.oid)
    })

    await check('an unresolved merge reports the conflict', async () => {
      const status = await service.status(conflict)
      assert.equal(status.changes.find((change) => change.path === 'f.txt')?.code, 'C')
    })

    await check('an unborn branch has a name but no commit', async () => {
      const info = await service.repoInfo(unborn)
      assert.ok(info.kind === 'repo' && info.head.unborn && info.head.branch === 'trunk')
      assert.equal((await service.status(unborn)).changes[0]?.code, 'U')
      assert.equal((await service.listBranches(unborn)).branches.length, 0)
      assert.equal((await service.lineChanges(unborn, 'new.txt')).untracked, true)
    })

    await check('the runner caps output, drops the partial record and refuses write subcommands', async () => {
      const capped = await runGit('ls-files', ['-z'], { cwd: repo, maxBytes: 30 })
      assert.equal(capped.truncated, true)
      assert.deepEqual(splitNul(capped.stdout.toString('utf-8')), ['app/-dash.txt', 'app/.gitignore'])
      await assert.rejects(() => runGit('commit' as never, ['-m', 'x'], { cwd: repo }))
    })

    await check('a range in a DIFF.md reaches git only as a commit, never as an option', async () => {
      const store = join(tmp, 'store')
      const victim = join(tmp, 'victim')
      const patch = ['diff --git a/app/src/a.ts b/app/src/a.ts', '--- a/app/src/a.ts', '+++ b/app/src/a.ts', '@@ -1,1 +1,1 @@', '-one', '+uno']
      const artifact = (range: string): string => [`- **Range:** \`${range}\``, `- **Project:** \`${repo}\``, '```diff', ...patch, '```', ''].join('\n')
      const load = async (range: string): ReturnType<typeof reconstructDiffFile> => {
        await write(join(store, 'DIFF.md'), artifact(range))
        return reconstructDiffFile(store, 'DIFF.md', 'app/src/a.ts')
      }
      const good = await load('main...HEAD')
      assert.equal(good.degraded, false)
      assert.ok(good.entry?.original.includes('two'))
      // git would open `victim:x`, so the file name must need no folder.
      patch.splice(0, 3, 'diff --git a/x b/x', '--- a/x', '+++ b/x')
      for (const range of [`--output=${victim}...HEAD`, `HEAD...--output=${victim}`, `--output=${victim}...--output=${victim}`]) {
        await write(join(store, 'DIFF.md'), artifact(range))
        await reconstructDiffFile(store, 'DIFF.md', 'x')
        assert.deepEqual((await readdir(tmp)).filter((name) => name.startsWith('victim')), [], range)
      }
    })

    const after = await Promise.all(gitDirs.map(hashTree))
    await check('no repository was written to', () => {
      assert.deepEqual(after, before)
      for (const dir of gitDirs) assert.equal(existsSync(join(dir, 'index.lock')), false)
    })

    console.log(`git service harness: ${passed} checks passed`)
  } finally {
    await rm(tmp, { recursive: true, force: true })
  }
}

main().catch((err: unknown) => {
  console.error(err)
  process.exitCode = 1
})
