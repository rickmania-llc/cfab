import type { ManifestCheckResult, StoreManifest } from '@shared/ipc'
import { manifestJsonPath } from './pathResolver'
import { readJsonFile } from './storeIo'

export type { ManifestCheckResult, ManifestState, StoreManifest } from '@shared/ipc'

/** The `store_schema_version` values this build can read. */
const SUPPORTED_STORE_SCHEMA_VERSIONS: readonly number[] = [1]

/**
 * `absent` covers a missing, unreadable or malformed manifest; a version this build does not know is
 * `unsupported`. Never throws.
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
