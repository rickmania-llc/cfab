import { lstat, readFile, realpath } from 'node:fs/promises'
import { join, sep } from 'node:path'
import { isSafeRelativePath } from './store/readScope'

/** Store evidence images ride the bundle host, so the unchanged `img-src 'self'` admits them. */
export const STORE_PREFIX = '/__store/'

const EVIDENCE_PATTERNS: readonly RegExp[] = [
  /^factory\/runs\/[^/]+\/evidence\/[^/]+\/[^/]+$/,
  /^planning\/epics\/[^/]+\/features\/[^/]+\/factory-runs\/[^/]+\/evidence\/[^/]+\/[^/]+$/
]

const IMAGE_TYPES: Readonly<Record<string, string>> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  gif: 'image/gif',
  webp: 'image/webp'
}

export interface StoreImage {
  bytes: Uint8Array
  contentType: string
}

function decodeSegments(encoded: string): string[] | null {
  const segments: string[] = []
  for (const raw of encoded.split('/')) {
    let segment: string
    try {
      segment = decodeURIComponent(raw)
    } catch {
      return null
    }
    if (!segment || segment === '.' || segment === '..' || segment.includes('/') || segment.includes('\\')) return null
    segments.push(segment)
  }
  return segments
}

/**
 * Reads one evidence image from the store, or null. The checks run in this order on purpose: decode per segment,
 * the read-scope guard, the two evidence path shapes, a lower-case image extension, a regular file that is not a
 * symlink, and last its real path inside the real evidence folder it was named under.
 */
export async function readStoreImage(encodedPath: string, cfabDir: string): Promise<StoreImage | null> {
  const segments = decodeSegments(encodedPath)
  if (!segments) return null
  const relPath = segments.join('/')
  if (!isSafeRelativePath(relPath)) return null
  if (!EVIDENCE_PATTERNS.some((pattern) => pattern.test(relPath))) return null
  const extension = /\.([a-z]+)$/.exec(segments[segments.length - 1])?.[1]
  const contentType = extension && Object.hasOwn(IMAGE_TYPES, extension) ? IMAGE_TYPES[extension] : undefined
  if (!contentType) return null

  try {
    const absolutePath = join(cfabDir, ...segments)
    const stats = await lstat(absolutePath)
    if (!stats.isFile() || stats.isSymbolicLink()) return null
    const [realFile, realEvidenceDir] = await Promise.all([
      realpath(absolutePath),
      realpath(join(cfabDir, ...segments.slice(0, -2)))
    ])
    if (!realFile.startsWith(realEvidenceDir + sep)) return null
    return { bytes: new Uint8Array(await readFile(realFile)), contentType }
  } catch {
    return null
  }
}
