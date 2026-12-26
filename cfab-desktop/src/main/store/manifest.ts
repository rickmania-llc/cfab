import type { ManifestCheckResult, StoreManifest } from '@shared/ipc'
import { manifestJsonPath } from './pathResolver'
import { readJsonFile } from './storeIo'

// `ManifestState`/`StoreManifest`/`ManifestCheckResult` are single-sourced
// in `@shared/ipc` (they cross the IPC boundary via `store.getStoreStatus`,
// RD R5) -- re-exported here so call sites that only need the manifest
// module don't have to reach into `@shared/ipc` themselves.
export type { ManifestCheckResult, ManifestState, StoreManifest } from '@shared/ipc'

/**
 * The `store_schema_version` values this reader build understands (RD R5).
 * D:1 has not landed a real store manifest yet at the time this feature
 * ships -- `1` is the first version number this reader (and the R7 fixture
 * generator) mints; a future D:1 bump extends this list, it never removes
 * from it silently.
 */
const SUPPORTED_STORE_SCHEMA_VERSIONS: readonly number[] = [1]

/**
 * Reads `manifest.json` at the cfab-dir root and classifies it into one
 * of three explicit states (RD R5) -- never a throw, never a misparse:
 *
 * - `supported`: `store_schema_version` is one this build understands.
 * - `unsupported`: the manifest parses but names a version this build does
 *   not understand -- a distinct, explicit "store version unsupported"
 *   state (never silently treated as compatible).
 * - `absent`: the file is missing, unreadable, or malformed (no manifest
 *   at all is the D:1-not-yet-landed case this RD must not hard-fail on;
 *   an unreadable/malformed file degrades to the same "unknown store
 *   version" bucket rather than a fourth, uncalled-for state).
 *
 * Call on startup and again after every `store:reloaded` (D:4's
 * branch-switch clean-reload signal) -- see `StoreReader.handleStoreReloaded`.
 */
export async function checkManifest(cfabDir: string): Promise<ManifestCheckResult> {
  const parsed = await readJsonFile<Partial<StoreManifest>>(manifestJsonPath(cfabDir))

  if (!parsed || typeof parsed.store_schema_version !== 'number') {
    return { state: 'absent', manifest: null }
  }

  const manifest: StoreManifest = {
    store_schema_version: parsed.store_schema_version,
    cli_version: parsed.cli_version,
    active_branch: parsed.active_branch,
    generation: parsed.generation
  }

  if (!SUPPORTED_STORE_SCHEMA_VERSIONS.includes(manifest.store_schema_version)) {
    return { state: 'unsupported', manifest }
  }

  return { state: 'supported', manifest }
}
