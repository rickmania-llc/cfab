import { readFile, stat } from 'node:fs/promises'

export interface RawArtifactResult {
  content: string
  exists: boolean
  mtime?: number
}

/**
 * A missing or unreadable file is `exists: false`, which drives the empty states; it never throws. It trusts the
 * path it is given: callers enforce the read scope.
 */
export async function readArtifact(absolutePath: string): Promise<RawArtifactResult> {
  try {
    const [content, stats] = await Promise.all([
      readFile(absolutePath, 'utf-8'),
      stat(absolutePath)
    ])
    return { content, exists: true, mtime: stats.mtimeMs }
  } catch {
    return { content: '', exists: false }
  }
}
