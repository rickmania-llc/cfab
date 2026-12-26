// The test-config editor's model: the seven checks as an explicit list, tolerant reads of a hand-edited
// file, a draft that is a deep copy of what was read, and the save payload the CLI accepts.
import { asObject } from '../../../shared/guards'
import type { TestCheckConfig, TestConfig, TestFileEntry, TestTrackConfig } from '../../../shared/types/knowledge'

export const CHECK_KEYS = ['lint', 'type_check', 'unit_tests', 'deploy', 'smoke_test', 'e2e', 'manual'] as const

export type CheckKey = (typeof CHECK_KEYS)[number]

export const CHECK_LABELS: Readonly<Record<CheckKey, string>> = {
  lint: 'Lint',
  type_check: 'Type Check',
  unit_tests: 'Unit Tests',
  deploy: 'Deploy',
  smoke_test: 'Smoke Test',
  e2e: 'E2E',
  manual: 'Manual'
}

export type CheckReading =
  | { state: 'ok'; enabled: boolean; instructions: string }
  | { state: 'missing'; enabled: false; instructions: '' }
  | { state: 'invalid'; enabled: boolean; instructions: string }

/** Reads one check without trusting it: a missing check, or one that is not an object with a boolean `enabled`, is flagged. */
export function asCheck(value: unknown): CheckReading {
  if (value === undefined) return { state: 'missing', enabled: false, instructions: '' }
  const check = asObject(value)
  if (!check || typeof check.enabled !== 'boolean') {
    const instructions = typeof check?.instructions === 'string' ? check.instructions : ''
    return { state: 'invalid', enabled: check?.enabled === true, instructions }
  }
  return {
    state: 'ok',
    enabled: check.enabled,
    instructions: typeof check.instructions === 'string' ? check.instructions : ''
  }
}

/** Where a `testconfig set` refusal points: the check or section, and the track or file row and field. */
export interface RefusalTarget {
  key: string | null
  index: number | null
  field: string | null
}

export function refusalTarget(details: Record<string, unknown> | undefined): RefusalTarget | null {
  if (!details || !('key' in details || 'index' in details || 'field' in details)) return null
  return {
    key: typeof details.key === 'string' ? details.key : null,
    index: typeof details.index === 'number' ? details.index : null,
    field: typeof details.field === 'string' ? details.field : null
  }
}

/** The value names each track defines, for the placeholders the deploy and e2e instructions can use. */
export function trackPlaceholders(config: TestConfig): Array<{ label: string; names: string[] }> {
  const tracks = Array.isArray(config.tracks) ? config.tracks : []
  return tracks.flatMap((track) => {
    const entry = asObject(track)
    if (!entry) return []
    const values = asObject(entry.values) ?? {}
    const label = typeof entry.label === 'string' && entry.label ? entry.label : String(entry.id ?? 'track')
    return [{ label, names: Object.keys(values) }]
  })
}

/** Listed files as rows; a value that is not a list reads as none, and the CLI refuses it until it is fixed. */
export function listedFiles(config: TestConfig): Array<{ source: string; dest: string }> {
  return (Array.isArray(config.files) ? config.files : []).map((entry) => {
    const file = asObject(entry)
    return {
      source: typeof file?.source === 'string' ? file.source : '',
      dest: typeof file?.dest === 'string' ? file.dest : ''
    }
  })
}

/** Edits one listed file's named fields, keeping any other key the entry carries and the list's order. */
export function patchFile(config: TestConfig, index: number, patch: Partial<Pick<TestFileEntry, 'source' | 'dest'>>): TestConfig {
  const files = Array.isArray(config.files) ? [...config.files] : []
  files[index] = { ...(asObject(files[index]) ?? { source: '', dest: '' }), ...patch } as TestFileEntry
  return { ...config, files }
}

export function addFile(config: TestConfig): TestConfig {
  const files = Array.isArray(config.files) ? config.files : []
  return { ...config, files: [...files, { source: '', dest: '' }] }
}

export function removeFile(config: TestConfig, index: number): TestConfig {
  const files = Array.isArray(config.files) ? config.files : []
  return { ...config, files: files.filter((_, position) => position !== index) }
}

export interface TrackRow {
  id: string
  label: string
  values: Array<[string, string]>
}

/** Tracks as rows; a malformed entry reads as empty fields, and the CLI names it if a save is attempted. */
export function trackRows(config: TestConfig): TrackRow[] {
  return (Array.isArray(config.tracks) ? config.tracks : []).map((entry) => {
    const track = asObject(entry)
    const values = asObject(track?.values) ?? {}
    return {
      id: typeof track?.id === 'string' ? track.id : '',
      label: typeof track?.label === 'string' ? track.label : '',
      values: Object.entries(values).map(([name, value]) => [name, typeof value === 'string' ? value : String(value)])
    }
  })
}

/** The values object rows save as; when two rows share a name the first keeps it, so no saved value is overwritten. */
export function valuesFromRows(rows: ReadonlyArray<readonly [string, string]>): Record<string, string> {
  const values: Record<string, string> = {}
  for (const [name, value] of rows) {
    if (!Object.hasOwn(values, name)) values[name] = value
  }
  return values
}

/** The names more than one row carries; only the first of those rows is saved. */
export function duplicateNames(rows: ReadonlyArray<readonly [string, string]>): Set<string> {
  const seen = new Set<string>()
  const duplicates = new Set<string>()
  for (const [name] of rows) {
    if (seen.has(name)) duplicates.add(name)
    seen.add(name)
  }
  return duplicates
}

/** The values object a track holds, as read; identity tells the editor whether its own rows are still current. */
export function trackValues(config: TestConfig, index: number): unknown {
  const tracks = Array.isArray(config.tracks) ? config.tracks : []
  return asObject(tracks[index])?.values
}

/** Edits one track's named fields, keeping any other key it carries and the list's order. */
export function patchTrack(
  config: TestConfig,
  index: number,
  patch: Partial<Pick<TestTrackConfig, 'id' | 'label'>> & { values?: Record<string, string> }
): TestConfig {
  const tracks = Array.isArray(config.tracks) ? [...config.tracks] : []
  const existing = asObject(tracks[index]) ?? { id: '', label: '', values: {} }
  tracks[index] = { ...existing, ...patch } as TestTrackConfig
  return { ...config, tracks }
}

export function addTrack(config: TestConfig): TestConfig {
  const tracks = Array.isArray(config.tracks) ? config.tracks : []
  return { ...config, tracks: [...tracks, { id: '', label: '', values: {} }] }
}

export function removeTrack(config: TestConfig, index: number): TestConfig {
  const tracks = Array.isArray(config.tracks) ? config.tracks : []
  return { ...config, tracks: tracks.filter((_, position) => position !== index) }
}

/** The editor's draft: a deep copy, so edits patch named fields and everything else is written back as read. */
export function cloneDraft(config: TestConfig | null): TestConfig {
  return structuredClone(config ?? {})
}

/** A missing file starts from every check off with empty instructions, which saves as not configured. */
export function emptyConfig(): TestConfig {
  return Object.fromEntries(CHECK_KEYS.map((key) => [key, { enabled: false, instructions: '' }]))
}

/** Patches one check's named fields, keeping any other key the check carries. */
export function patchCheck(draft: TestConfig, key: CheckKey, patch: Partial<Pick<TestCheckConfig, 'enabled' | 'instructions'>>): TestConfig {
  const existing = asObject(draft[key])
  const reading = asCheck(draft[key])
  const base = existing ?? {}
  return {
    ...draft,
    [key]: { ...base, enabled: reading.enabled, instructions: reading.instructions, ...patch }
  }
}

/** The `testconfig set` body: all seven checks made valid, every other key written back unchanged and in order. */
export function buildSavePayload(draft: TestConfig): TestConfig {
  const payload: TestConfig = { ...draft }
  for (const key of CHECK_KEYS) {
    const existing = asObject(draft[key])
    const reading = asCheck(draft[key])
    payload[key] = { ...(existing ?? {}), enabled: reading.enabled, instructions: reading.instructions }
  }
  return payload
}
