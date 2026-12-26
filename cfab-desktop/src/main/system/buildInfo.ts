// The product's version, commit and build date, from the build-info.json the package build copies into resources.

import { join } from 'node:path'
import type { SystemInfo } from '../../shared/types/system'

export interface BuildInfoOptions {
  packaged: boolean
  appVersion: string
  resourcesPath: string
  /** The file's text, or null when it cannot be read. */
  readText: (path: string) => Promise<string | null>
}

/** A packaged app's version is always app.getVersion(); the file supplies only the commit and the date. */
export async function readBuildInfo(options: BuildInfoOptions): Promise<SystemInfo['product']> {
  if (!options.packaged) return { version: 'dev', packaged: false, commit: null, builtAt: null }
  let build: unknown = null
  try {
    const text = await options.readText(join(options.resourcesPath, 'build-info.json'))
    build = text === null ? null : JSON.parse(text)
  } catch {
    build = null
  }
  const fields = build !== null && typeof build === 'object' && !Array.isArray(build) ? (build as Record<string, unknown>) : {}
  return {
    version: options.appVersion,
    packaged: true,
    commit: typeof fields.commit === 'string' ? fields.commit : null,
    builtAt: typeof fields.built_at === 'string' ? fields.built_at : null
  }
}

/** The version in `cfab, version <version>`, or null for any other output. */
export function parseCliVersion(output: string): string | null {
  const match = /^cfab, version (\S+)\s*$/.exec(output.trim())
  return match ? match[1] : null
}
