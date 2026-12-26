import { readFile, stat } from 'node:fs/promises'

const T24_RE = /(\d{4}-\d{2}-\d{2})T24:00:00/g

function fixT24(_match: string, datePart: string): string {
  const next = new Date(`${datePart}T00:00:00.000Z`)
  next.setUTCDate(next.getUTCDate() + 1)
  return `${next.toISOString().slice(0, 10)}T00:00:00`
}

/**
 * Recursively normalizes invalid `T24:00:00` timestamps (schemas.md
 * declares them invalid, but real stores contain them) -- mirrors
 * `planning_service.py`'s `_sanitize_timestamps`/`_fix_t24` so a stray
 * `T24:00:00` is a shrug, not a parse failure (RD "Patterns to Follow" --
 * malformed-timestamp tolerance).
 */
export function sanitizeTimestamps<T>(value: T): T {
  if (typeof value === 'string') {
    return value.replace(T24_RE, fixT24) as unknown as T
  }
  if (Array.isArray(value)) {
    return value.map((item) => sanitizeTimestamps(item)) as unknown as T
  }
  if (value !== null && typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const [key, entryValue] of Object.entries(value as Record<string, unknown>)) {
      out[key] = sanitizeTimestamps(entryValue)
    }
    return out as unknown as T
  }
  return value
}

/**
 * Reads and parses a JSON file, returning `undefined` on any failure
 * (missing file, invalid JSON, unreadable) -- mirrors `_read_json`'s "any
 * exception -> None" discipline (RD "Patterns to Follow" -- resilience =
 * typed empty, never throw). Never rejects.
 */
export async function readJsonFile<T>(path: string): Promise<T | undefined> {
  try {
    const raw = await readFile(path, 'utf-8')
    return sanitizeTimestamps(JSON.parse(raw) as T)
  } catch {
    return undefined
  }
}

/**
 * Reads a markdown/text file, returning `''` on any failure (missing,
 * unreadable) -- mirrors `_read_markdown`. Never rejects.
 */
export async function readMarkdownFile(path: string): Promise<string> {
  try {
    return await readFile(path, 'utf-8')
  } catch {
    return ''
  }
}

/** Whether a file exists, without throwing. */
export async function fileExists(path: string): Promise<boolean> {
  try {
    await stat(path)
    return true
  } catch {
    return false
  }
}
