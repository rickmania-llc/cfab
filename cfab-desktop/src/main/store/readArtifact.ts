import { readFile, stat } from 'node:fs/promises'

/** The raw result of reading one absolute file path -- `path` is added by
 * the caller (it knows the cfab-dir-relative path the read was requested
 * with; this primitive only ever sees the resolved absolute path). */
export interface RawArtifactResult {
  content: string
  exists: boolean
  mtime?: number
}

/**
 * The generic markdown/artifact read primitive (RD R3 -- resolves ui-port
 * grail Open Question 2). Returns `{content, exists}` (+ optional `mtime`)
 * for an absolute path and **never throws** -- a present, readable file
 * yields `exists:true` + its content; a missing or unreadable file yields
 * `exists:false` (not an exception). `exists:false` is load-bearing: it
 * gates the ported empty states (`useDocument`/`useGrail`/`useShard`).
 *
 * Mirrors the port readers' `_read_markdown` resilience discipline (any
 * exception -> empty result), extended with the `exists`/`mtime` fields the
 * RD's OQ2 resolution requires. Path-scope enforcement (never traverse
 * above the cfab-dir root, never open `knowledge.db`/`embeddings.npz`) is
 * the caller's responsibility (see `readScope.ts`) -- this primitive trusts
 * whatever absolute path it is given.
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
