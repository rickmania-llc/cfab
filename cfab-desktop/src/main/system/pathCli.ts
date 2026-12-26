// The `cfab` a terminal would run: the first executable on the PATH the app inherited, unless it is the bundled one.

import type { CliExecutable } from '../cli/cliPath'

export { isPathCliFlagged } from '../../shared/pathCliFlag'

export const PATH_CLI_VERSION_TIMEOUT_MS = 5000

export interface PathCliFs {
  isExecutableFile: (path: string) => Promise<boolean>
  realpath: (path: string) => Promise<string>
}

export interface FindPathCliOptions {
  cli: CliExecutable
  pathEnv: string | undefined
  fs: PathCliFs
  /** Asks that executable for `--version`; null when it gave none in time. */
  queryVersion: (path: string, timeoutMs: number) => Promise<string | null>
}

export async function findPathCli(options: FindPathCliOptions): Promise<{ path: string; version: string | null } | null> {
  if (!options.cli.bundled) return null
  for (const folder of (options.pathEnv ?? '').split(':')) {
    if (!folder) continue
    const candidate = `${folder.replace(/\/+$/, '')}/cfab`
    if (!(await options.fs.isExecutableFile(candidate))) continue
    const [real, bundled] = await Promise.all([
      options.fs.realpath(candidate).catch(() => candidate),
      options.fs.realpath(options.cli.executable).catch(() => options.cli.executable)
    ])
    if (real === bundled) return null
    return { path: candidate, version: await options.queryVersion(candidate, PATH_CLI_VERSION_TIMEOUT_MS) }
  }
  return null
}
