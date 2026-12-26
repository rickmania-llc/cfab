// Which `cfab` the app runs. Imports nothing from Electron, so the system harness can load it under plain Node.

import { dirname, isAbsolute, join } from 'node:path'

export interface CliExecutable {
  executable: string
  bundled: boolean
}

export interface ResolveCliOptions {
  packaged: boolean
  resourcesPath: string
  env: Record<string, string | undefined>
  exists: (path: string) => boolean
}

export const CLI_OVERRIDE_ENV = 'CFAB_DESKTOP_CLI'
const BARE_CLI: CliExecutable = { executable: 'cfab', bundled: false }

export function bundledCliPath(resourcesPath: string): string {
  return join(resourcesPath, 'cfab-cli', 'cfab')
}

/** A packaged app only ever trusts its own resources; the override exists for development and the sandbox. */
export function resolveCliExecutable(options: ResolveCliOptions): CliExecutable {
  if (options.packaged) {
    const bundled = bundledCliPath(options.resourcesPath)
    return options.exists(bundled) ? { executable: bundled, bundled: true } : { ...BARE_CLI }
  }
  const override = options.env[CLI_OVERRIDE_ENV]
  if (override && isAbsolute(override) && options.exists(override)) {
    return { executable: override, bundled: true }
  }
  return { ...BARE_CLI }
}

let current: CliExecutable = { ...BARE_CLI }

export function setCliExecutable(value: CliExecutable): void {
  current = { ...value }
}

export function getCliExecutable(): CliExecutable {
  return { ...current }
}

/** A session's environment, with the bundled CLI's folder first on PATH so its shell finds the same `cfab`. */
export function sessionEnvironment<T extends Record<string, string | undefined>>(cli: CliExecutable, env: T): T {
  if (!cli.bundled) return { ...env }
  const folder = dirname(cli.executable)
  const rest = env.PATH ? env.PATH.split(':').filter((entry) => entry !== folder) : []
  return { ...env, PATH: [folder, ...rest].join(':') }
}
