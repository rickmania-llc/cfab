// Fuzzy file matching for quick open: the query is a subsequence of the path, ranked like an editor's file finder --
// matches in the file name, at word starts and in consecutive runs beat scattered ones, and shorter paths win ties.

export interface FuzzyMatch {
  path: string
  score: number
  /** Indexes into `path` of the matched characters, for highlighting. */
  positions: number[]
}

const WORD_BREAKS = new Set(['/', '-', '_', '.', ' '])

function isWordStart(path: string, index: number): boolean {
  if (index === 0) return true
  const previous = path[index - 1]
  if (WORD_BREAKS.has(previous)) return true
  return previous === previous.toLowerCase() && path[index] !== path[index].toLowerCase()
}

// Greedy left to right from `start`; preferring word starts can skip the only usable match, so callers retry without.
function matchFrom(path: string, lower: string, query: string, start: number, preferWordStarts: boolean): number[] | null {
  const positions: number[] = []
  let cursor = start
  for (const char of query) {
    let found = -1
    for (let index = cursor; index < lower.length; index += 1) {
      if (lower[index] !== char) continue
      if (found === -1) found = index
      if (!preferWordStarts) break
      if (isWordStart(path, index)) {
        found = index
        break
      }
      if (positions.length > 0 && index === positions[positions.length - 1] + 1) break
    }
    if (found === -1) return null
    positions.push(found)
    cursor = found + 1
  }
  return positions
}

function score(path: string, positions: readonly number[], baseStart: number): number {
  let total = 0
  for (let index = 0; index < positions.length; index += 1) {
    const position = positions[index]
    total += 1
    if (position >= baseStart) total += 2
    if (position === baseStart) total += 6
    if (isWordStart(path, position)) total += 4
    if (index > 0 && position === positions[index - 1] + 1) total += 5
  }
  return total - path.length * 0.02
}

export function fuzzyMatch(rawQuery: string, path: string): FuzzyMatch | null {
  const query = rawQuery.replace(/\s+/g, '').toLowerCase()
  if (!query) return { path, score: 0, positions: [] }
  const lower = path.toLowerCase()
  const baseStart = path.lastIndexOf('/') + 1
  const positions =
    matchFrom(path, lower, query, baseStart, true) ??
    matchFrom(path, lower, query, baseStart, false) ??
    matchFrom(path, lower, query, 0, true) ??
    matchFrom(path, lower, query, 0, false)
  if (!positions) return null
  return { path, score: score(path, positions, baseStart), positions }
}

export function fuzzyFilter(query: string, paths: readonly string[], limit: number): FuzzyMatch[] {
  const matches: FuzzyMatch[] = []
  for (const path of paths) {
    const match = fuzzyMatch(query, path)
    if (match) matches.push(match)
  }
  matches.sort((a, b) => b.score - a.score || a.path.length - b.path.length || a.path.localeCompare(b.path))
  return matches.slice(0, limit)
}
