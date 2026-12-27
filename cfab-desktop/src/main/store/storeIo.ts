import { readFile, stat } from 'node:fs/promises'

const T24_RE = /(\d{4}-\d{2}-\d{2})T24:00:00/g

function fixT24(_match: string, datePart: string): string {
  const next = new Date(`${datePart}T00:00:00.000Z`)
  next.setUTCDate(next.getUTCDate() + 1)
  return `${next.toISOString().slice(0, 10)}T00:00:00`
}

/** Rewrites `T24:00:00` to the next day's midnight: the store schema forbids it, but real stores contain it. */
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

/** `undefined` for a missing, unreadable or invalid file; never rejects. */
export async function readJsonFile<T>(path: string): Promise<T | undefined> {
  try {
    const raw = await readFile(path, 'utf-8')
    return sanitizeTimestamps(JSON.parse(raw) as T)
  } catch {
    return undefined
  }
}

/** `''` for a missing or unreadable file; never rejects. */
export async function readMarkdownFile(path: string): Promise<string> {
  try {
    return await readFile(path, 'utf-8')
  } catch {
    return ''
  }
}

export async function fileExists(path: string): Promise<boolean> {
  try {
    await stat(path)
    return true
  } catch {
    return false
  }
}
